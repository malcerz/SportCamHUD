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


def _abort_socket(sock, fd=None):
    """Safely abort socket and unblock any waiting thread (handshake or read)."""
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass
    if fd is not None and fd > 0 and os.name == "nt":
        try:
            import ctypes
            ctypes.windll.ws2_32.shutdown(fd, 2)
            ctypes.windll.ws2_32.closesocket(fd)
        except Exception:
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
        self._active_fd = None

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
        with self._condition:
            if self._stopping or self._closed:
                _abort_socket(sock)
            else:
                self._active_socket = sock
                try:
                    self._active_fd = sock.fileno()
                except Exception:
                    self._active_fd = None

    def unregister_socket(self, sock=None):
        with self._condition:
            if sock is None or self._active_socket is sock:
                self._active_socket = None
                self._active_fd = None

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
            self._active_fd = None

    def stop(self, timeout: float = 0.5) -> bool:
        """Gracefully stop worker, abort active socket, and clear queued tasks with bounded timeout."""
        with self._condition:
            self._stopping = True
            self._closed = True
            self._pending.clear()
            sock = self._active_socket
            fd = self._active_fd
            self._active_socket = None
            self._active_fd = None
            if sock is not None or fd is not None:
                _abort_socket(sock, fd)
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
                self._thread = threading.Thread(target=self._run, name="TeleM-PreviewTiles", daemon=True)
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
    """Scoped HTTP connection: tracks socket exclusively for the prefetch worker thread."""

    def connect(self):
        super().connect()
        if threading.current_thread().name == "TeleM-PreviewTiles":
            preview_viewport_prefetch.register_socket(self.sock)

    def getresponse(self, *args, **kwargs):
        resp = super().getresponse(*args, **kwargs)
        if threading.current_thread().name == "TeleM-PreviewTiles":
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
    """Scoped HTTPS connection: intercepts handshake and read for rapid abort without global monkeypatch."""

    def connect(self):
        self.sock = self._create_connection(
            (self.host, self.port), self.timeout, self.source_address
        )
        try:
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        if self._tunnel_host:
            self._tunnel()

        is_prefetch = (threading.current_thread().name == "TeleM-PreviewTiles")
        if is_prefetch:
            preview_viewport_prefetch.register_socket(self.sock)

        server_hostname = self._tunnel_host if self._tunnel_host else self.host
        self.sock = self._context.wrap_socket(
            self.sock,
            server_hostname=server_hostname,
            do_handshake_on_connect=False,
        )
        if is_prefetch:
            preview_viewport_prefetch.register_socket(self.sock)

        self.sock.do_handshake()

    def getresponse(self, *args, **kwargs):
        resp = super().getresponse(*args, **kwargs)
        if threading.current_thread().name == "TeleM-PreviewTiles":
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
    def __init__(self, debuglevel=None, context=None, check_hostname=None):
        super().__init__(debuglevel=debuglevel, context=context, check_hostname=check_hostname)
        self._custom_context = context

    def https_open(self, req):
        ctx = self._custom_context
        if ctx is None:
            ctx = http.client._create_https_context()
        return self.do_open(_PrefetchHTTPSConnection, req, context=ctx)


# Install custom handlers in the default urllib opener using official install_opener API.
# Absolutely ZERO monkeypatching of socket, ssl, or urllib.request classes/functions!
_prefetch_opener = urllib.request.build_opener(_PrefetchHTTPHandler, _PrefetchHTTPSHandler)
urllib.request.install_opener(_prefetch_opener)

atexit.register(preview_viewport_prefetch.stop)
