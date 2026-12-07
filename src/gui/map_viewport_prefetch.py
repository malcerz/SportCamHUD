"""One bounded, deduplicated worker for interactive map viewport requests."""
import atexit
from collections import OrderedDict
import http.client
import os
import socket
import ssl
import threading
import time
import urllib.request

SC_H_PREVIEW_TILES_THREAD = "SC_H-PreviewTiles"


def _abort_socket(sock):
    """Safely abort socket and unblock any waiting thread (connect, tunnel, handshake or read).

    Uses controlled Python socket API with idempotent OS descriptor release (_real_close).
    Excludes double-closure and eliminates descriptor reuse races on Windows without native ws2_32.
    """
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            if hasattr(sock, "_real_close"):
                sock._real_close()
            sock.close()
        except OSError:
            pass


class PreviewViewportPrefetch:
    def __init__(self, retry_delay=10.0):
        self._condition = threading.Condition()
        self._pending = OrderedDict()
        self._active = None
        self._recent = OrderedDict()
        self._thread = None
        self._revision = 0
        self._retry_delay = retry_delay
        self.threads_started = 0
        self._stopping = False
        self._closed = False
        self._active_socket = None
        self._opener = None

    @property
    def opener(self) -> urllib.request.OpenerDirector:
        """Dedicated OpenerDirector instance for the map viewport prefetcher."""
        if self._opener is None:
            self._opener = get_prefetch_opener()
        return self._opener

    def open(self, fullurl, data=None, timeout=None):
        """Execute an HTTP/HTTPS request using the isolated prefetch opener."""
        if timeout is None:
            return self.opener.open(fullurl, data=data)
        return self.opener.open(fullurl, data=data, timeout=timeout)

    @property
    def revision(self):
        with self._condition:
            return self._revision

    @property
    def is_stopping(self) -> bool:
        with self._condition:
            return self._stopping or self._closed

    @property
    def is_closed(self) -> bool:
        with self._condition:
            return self._closed

    def register_socket(self, sock):
        """Track active socket/SSLSocket for rapid cancellation."""
        with self._condition:
            if self._stopping or self._closed:
                _abort_socket(sock)
            else:
                self._active_socket = sock

    def unregister_socket(self, sock=None):
        """Safely unregister the active socket descriptor."""
        with self._condition:
            if sock is None or self._active_socket is sock:
                self._active_socket = None

    def cancel(self):
        """Clear queued viewport tasks without stopping the worker thread."""
        with self._condition:
            self._pending.clear()

    def reset(self):
        """Reset stopped/closed state (used in tests or session restart)."""
        with self._condition:
            self._stopping = False
            self._closed = False
            self._pending.clear()
            self._active_socket = None

    def stop(self, timeout: float = 0.5) -> bool:
        """Gracefully stop worker, abort active socket, and clear queued tasks with bounded timeout."""
        with self._condition:
            self._stopping = True
            self._closed = True
            self._pending.clear()
            sock = self._active_socket
            self._active_socket = None
            if sock is not None:
                _abort_socket(sock)
            self._condition.notify_all()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=timeout)
        return t is None or not t.is_alive()

    def schedule(self, key, task):
        with self._condition:
            if self._closed or self._stopping:
                return False
            if key == self._active or key in self._pending:
                return False
            if time.monotonic() - self._recent.get(key, float("-inf")) < self._retry_delay:
                return False
            self._pending[key] = task
            while len(self._pending) > 8:
                self._pending.popitem(last=False)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name=SC_H_PREVIEW_TILES_THREAD, daemon=True)
                self.threads_started += 1
                self._thread.start()
            self._condition.notify()
            return True

    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: bool(self._pending) or self._stopping or self._closed)
                if self._stopping or self._closed:
                    break
                key, task = self._pending.popitem(last=True)
                self._active = key
            try:
                if not (self._stopping or self._closed):
                    task()
            except Exception:
                pass  # Preview retains its route and marker while offline.
            finally:
                self.unregister_socket()
                with self._condition:
                    self._revision += 1
                    self._recent[key] = time.monotonic()
                    while len(self._recent) > 128:
                        self._recent.popitem(last=False)
                    self._active = None


preview_viewport_prefetch = PreviewViewportPrefetch()


class _PrefetchHTTPConnection(http.client.HTTPConnection):
    """Scoped HTTP connection: tracks socket exclusively for prefetch worker requests."""

    def connect(self):
        super().connect()
        if threading.current_thread().name == SC_H_PREVIEW_TILES_THREAD:
            preview_viewport_prefetch.register_socket(self.sock)

    def getresponse(self, *args, **kwargs):
        resp = super().getresponse(*args, **kwargs)
        if threading.current_thread().name == SC_H_PREVIEW_TILES_THREAD:
            sock = getattr(self, "sock", None)
            orig_close = resp.close
            def _wrapped_close():
                try:
                    preview_viewport_prefetch.unregister_socket(sock)
                finally:
                    orig_close()
            resp.close = _wrapped_close
        return resp


class _PrefetchHTTPSConnection(http.client.HTTPSConnection):
    """Scoped HTTPS connection: intercepts connect, tunnel, handshake and read for rapid abort."""

    def connect(self):
        self.sock = self._create_connection(
            (self.host, self.port), self.timeout, self.source_address
        )
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

        is_prefetch_thread = (threading.current_thread().name == SC_H_PREVIEW_TILES_THREAD)
        if is_prefetch_thread:
            preview_viewport_prefetch.register_socket(self.sock)

        try:
            if self._tunnel_host:
                self._tunnel()

            server_hostname = self._tunnel_host if self._tunnel_host else self.host
            ssl_sock = self._context.wrap_socket(
                self.sock,
                server_hostname=server_hostname,
                do_handshake_on_connect=False,
            )
            self.sock = ssl_sock
            if is_prefetch_thread:
                preview_viewport_prefetch.register_socket(self.sock)

            self.sock.do_handshake()
        except:
            if is_prefetch_thread:
                preview_viewport_prefetch.unregister_socket(self.sock)
            raise

    def getresponse(self, *args, **kwargs):
        resp = super().getresponse(*args, **kwargs)
        if threading.current_thread().name == SC_H_PREVIEW_TILES_THREAD:
            sock = getattr(self, "sock", None)
            orig_close = resp.close
            def _wrapped_close():
                try:
                    preview_viewport_prefetch.unregister_socket(sock)
                finally:
                    orig_close()
            resp.close = _wrapped_close
        return resp


class _PrefetchHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PrefetchHTTPConnection, req)


class _PrefetchHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, debuglevel=0, context=None, check_hostname=None):
        super().__init__(debuglevel=debuglevel, context=context, check_hostname=check_hostname)
        self._custom_context = context

    def https_open(self, req):
        # P10.53B: on Python 3.12+ http.client._create_https_context requires
        # ``http_version``; the bare call raised TypeError for every Preview
        # tile, and that failure put the shared Esri client into a 30 s
        # back-off that starved the project map preparation.
        ctx = self._custom_context
        if ctx is None:
            factory = getattr(http.client, "_create_https_context", None)
            if factory is not None:
                try:
                    ctx = factory(11)  # HTTP/1.1, as urllib.request.HTTPSHandler does
                except TypeError:
                    ctx = factory()
            else:
                ctx = getattr(self, "_context", None) or ssl.create_default_context()
        return self.do_open(_PrefetchHTTPSConnection, req, context=ctx)


_opener_lock = threading.Lock()
_prefetch_opener_instance = None


def get_prefetch_opener() -> urllib.request.OpenerDirector:
    """Build or return the dedicated prefetch opener.

    NEVER calls urllib.request.install_opener() and never modifies global urllib.request._opener.
    Retains full standard library support for HTTPS, TLS verification, SNI, redirects, and proxies.
    """
    global _prefetch_opener_instance
    if _prefetch_opener_instance is None:
        with _opener_lock:
            if _prefetch_opener_instance is None:
                _prefetch_opener_instance = urllib.request.build_opener(
                    _PrefetchHTTPHandler, _PrefetchHTTPSHandler
                )
    return _prefetch_opener_instance


atexit.register(preview_viewport_prefetch.stop)
