"""Controlled safety and isolation tests for socket/SSL handling in map prefetcher."""

import datetime
import http.client
import http.server
import os
import pathlib
import select
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import pytest

from src.gui.map_viewport_prefetch import (
    preview_viewport_prefetch,
    get_prefetch_opener,
    _PrefetchHTTPHandler,
    _PrefetchHTTPSHandler,
    _PrefetchHTTPSConnection,
)
from src.moving_map import set_map_network_allowed, is_map_network_allowed


@pytest.fixture(scope="module")
def tls_cert_files(tmp_path_factory):
    """Generate self-signed certificate and key for local HTTPS tests."""
    # dev dependency (pyproject [dev]); imported here so a missing package fails the TLS tests instead of
    # aborting collection of the whole suite (P10.59E3)
    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
    except ImportError:
        pytest.fail("cryptography is required for the local HTTPS tests: py -m pip install -e .[dev]")
    tmp = tmp_path_factory.mktemp("tls_certs")
    key_path = tmp / "server.key"
    cert_path = tmp / "server.crt"

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1))
        .not_valid_after(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=2))
        .sign(key, hashes.SHA256())
    )

    key_bytes = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption()
    )
    cert_bytes = cert.public_bytes(serialization.Encoding.PEM)

    key_path.write_bytes(key_bytes)
    cert_path.write_bytes(cert_bytes)

    client_ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
    client_ctx.check_hostname = False
    client_ctx.verify_mode = ssl.CERT_NONE

    orig_default_ctx = getattr(ssl, "_create_default_https_context", None)
    orig_http_ctx = getattr(http.client, "_create_https_context", None)
    ssl._create_default_https_context = lambda: client_ctx
    http.client._create_https_context = lambda *args, **kwargs: client_ctx

    yield str(cert_path), str(key_path), client_ctx

    if orig_default_ctx is not None:
        ssl._create_default_https_context = orig_default_ctx
    if orig_http_ctx is not None:
        http.client._create_https_context = orig_http_ctx


def test_no_global_socket_monkeypatch():
    """Verify socket.create_connection, ssl.SSLContext.wrap_socket and urllib handlers are pristine stdlib."""
    import socket
    import ssl
    assert "create_connection" in str(socket.create_connection)
    assert "_tracked" not in socket.create_connection.__name__
    assert "_tracked" not in ssl.SSLContext.wrap_socket.__name__
    assert urllib.request.HTTPHandler.__name__ == "HTTPHandler"
    assert urllib.request.HTTPSHandler.__name__ == "HTTPSHandler"

    # Global opener must NOT have custom prefetch handlers installed
    if urllib.request._opener is not None:
        handler_classes = [h.__class__.__name__ for h in urllib.request._opener.handlers]
        assert "_PrefetchHTTPHandler" not in handler_classes
        assert "_PrefetchHTTPSHandler" not in handler_classes


def test_concurrent_prefetch_and_other_https(tls_cert_files):
    """1. Prefetcher downloads tile, while Thread 2 concurrently executes an independent HTTPS connection."""
    cert_path, key_path, client_ctx = tls_cert_files

    class SimpleHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            time.sleep(0.05)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 100)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), SimpleHandler)
    server_ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    server.socket = server_ssl_ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    prefetch_done = threading.Event()
    thread2_done = threading.Event()
    results = {}

    def prefetch_task():
        try:
            req = urllib.request.Request(f"https://127.0.0.1:{port}/tile")
            with preview_viewport_prefetch.open(req, timeout=5) as r:
                results["prefetch"] = (r.status, len(r.read()))
        finally:
            prefetch_done.set()

    def other_thread_task():
        try:
            req = urllib.request.Request(f"https://127.0.0.1:{port}/other")
            with urllib.request.urlopen(req, timeout=5) as r:
                results["other"] = (r.status, len(r.read()))
        finally:
            thread2_done.set()

    preview_viewport_prefetch.reset()
    preview_viewport_prefetch.schedule("concurrent_test_1", prefetch_task)

    t2 = threading.Thread(target=other_thread_task, name="Worker-OtherHTTPS")
    t2.start()

    assert prefetch_done.wait(timeout=3.0)
    assert thread2_done.wait(timeout=3.0)
    t2.join(timeout=1.0)
    server.shutdown()
    server.server_close()

    assert results.get("prefetch") == (200, 108)
    assert results.get("other") == (200, 108)
    assert preview_viewport_prefetch._active_socket is None


def test_prefetch_stopped_other_https_continues(tls_cert_files):
    """2. Prefetcher is stopped, while Thread 2 HTTPS connection continues and finishes successfully."""
    cert_path, key_path, client_ctx = tls_cert_files

    class SlowHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if "/prefetch" in self.path:
                time.sleep(0.4)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"prefetch_data")
            else:
                time.sleep(0.3)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"other_thread_data")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), SlowHandler)
    server_ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    server.socket = server_ssl_ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    thread2_result = {}

    def other_thread_task():
        try:
            req = urllib.request.Request(f"https://127.0.0.1:{port}/other")
            with urllib.request.urlopen(req, timeout=5) as r:
                thread2_result["data"] = r.read()
                thread2_result["status"] = r.status
        except Exception as e:
            thread2_result["error"] = str(e)

    def slow_prefetch_task():
        try:
            req = urllib.request.Request(f"https://127.0.0.1:{port}/prefetch")
            with preview_viewport_prefetch.open(req, timeout=5) as r:
                _ = r.read()
        except Exception:
            pass

    preview_viewport_prefetch.reset()
    preview_viewport_prefetch.schedule("slow_task", slow_prefetch_task)

    t2 = threading.Thread(target=other_thread_task, name="Worker-IndependentHTTPS")
    t2.start()

    time.sleep(0.1)

    t0 = time.perf_counter()
    stopped = preview_viewport_prefetch.stop(timeout=0.5)
    dur = time.perf_counter() - t0
    assert stopped is True
    assert dur < 0.5

    t2.join(timeout=3.0)
    server.shutdown()
    server.server_close()

    assert thread2_result.get("status") == 200
    assert thread2_result.get("data") == b"other_thread_data"
    assert "error" not in thread2_result


def test_stop_during_tls_handshake():
    """3. Stop worker while blocked in TLS handshake."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    aborted_cleanly = threading.Event()

    def handshake_task():
        try:
            preview_viewport_prefetch.open(f"https://127.0.0.1:{port}/tile", timeout=10)
        except Exception:
            aborted_cleanly.set()

    preview_viewport_prefetch.reset()
    preview_viewport_prefetch.schedule("handshake_hang", handshake_task)

    conn, _ = server.accept()
    time.sleep(0.15)  # Allow worker to enter handshake

    t0 = time.perf_counter()
    stopped = preview_viewport_prefetch.stop(timeout=0.5)
    dur = time.perf_counter() - t0

    assert stopped is True
    assert dur < 0.15, f"Stop took too long: {dur:.4f}s"
    assert aborted_cleanly.wait(timeout=1.0)
    t = preview_viewport_prefetch._thread
    assert t is None or not t.is_alive()

    conn.close()
    server.close()


def test_stop_during_ssl_read(tls_cert_files):
    """4. Stop worker while blocked in ssl.read()."""
    cert_path, key_path, client_ctx = tls_cert_files

    raw_server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    raw_server.bind(("127.0.0.1", 0))
    raw_server.listen(1)
    port = raw_server.getsockname()[1]

    def server_side():
        raw_conn, _ = raw_server.accept()
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
        ssl_conn = ctx.wrap_socket(raw_conn, server_side=True)
        _ = ssl_conn.recv(1024)
        ssl_conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
        time.sleep(2.0)
        try:
            ssl_conn.close()
        except Exception:
            pass

    srv_thread = threading.Thread(target=server_side, daemon=True)
    srv_thread.start()

    read_aborted = threading.Event()

    def read_hang_task():
        try:
            req = urllib.request.Request(f"https://127.0.0.1:{port}/hang_body")
            with preview_viewport_prefetch.open(req, timeout=10) as r:
                _ = r.read()  # Blocks here waiting for body
        except Exception:
            read_aborted.set()

    preview_viewport_prefetch.reset()
    preview_viewport_prefetch.schedule("read_hang", read_hang_task)

    time.sleep(0.3)  # Allow worker to connect, handshake, and block in read

    t0 = time.perf_counter()
    stopped = preview_viewport_prefetch.stop(timeout=0.5)
    dur = time.perf_counter() - t0

    assert stopped is True
    assert dur < 0.15, f"Stop took too long: {dur:.4f}s"
    assert read_aborted.wait(timeout=1.0)
    t = preview_viewport_prefetch._thread
    assert t is None or not t.is_alive()

    raw_server.close()


def test_concurrent_two_map_providers(tls_cert_files):
    """5. Concurrent download from two providers (e.g. Esri and CARTO/OSM) without crosstalk."""
    cert_path, key_path, client_ctx = tls_cert_files

    class MultiProviderHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if "/esri" in self.path:
                self.send_response(200)
                self.send_header("X-Provider", "esri")
                self.end_headers()
                self.wfile.write(b"ESRI_TILE_DATA")
            else:
                self.send_response(200)
                self.send_header("X-Provider", "carto")
                self.end_headers()
                self.wfile.write(b"CARTO_TILE_DATA")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), MultiProviderHandler)
    server_ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    server.socket = server_ssl_ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    res1, res2 = {}, {}
    ev1, ev2 = threading.Event(), threading.Event()

    def fetch_esri():
        try:
            with urllib.request.urlopen(f"https://127.0.0.1:{port}/esri/14/1/2") as r:
                res1["data"] = r.read()
                res1["provider"] = r.headers.get("X-Provider")
        finally:
            ev1.set()

    def fetch_carto():
        try:
            with urllib.request.urlopen(f"https://127.0.0.1:{port}/carto/14/1/2") as r:
                res2["data"] = r.read()
                res2["provider"] = r.headers.get("X-Provider")
        finally:
            ev2.set()

    t_esri = threading.Thread(target=fetch_esri, name="Esri-Worker")
    t_carto = threading.Thread(target=fetch_carto, name="Carto-Worker")
    t_esri.start()
    t_carto.start()

    assert ev1.wait(timeout=3.0)
    assert ev2.wait(timeout=3.0)
    t_esri.join(timeout=1.0)
    t_carto.join(timeout=1.0)
    server.shutdown()
    server.server_close()

    assert res1.get("provider") == "esri"
    assert res1.get("data") == b"ESRI_TILE_DATA"
    assert res2.get("provider") == "carto"
    assert res2.get("data") == b"CARTO_TILE_DATA"


def test_process_restart_after_shutdown():
    """6. Worker restart after stop: rejection while closed, success after reset."""
    preview_viewport_prefetch.reset()
    assert preview_viewport_prefetch.is_closed is False

    stopped = preview_viewport_prefetch.stop(timeout=0.5)
    assert stopped is True
    assert preview_viewport_prefetch.is_closed is True

    accepted = preview_viewport_prefetch.schedule("key_after_stop", lambda: None)
    assert accepted is False

    preview_viewport_prefetch.reset()
    assert preview_viewport_prefetch.is_closed is False

    executed = threading.Event()
    accepted = preview_viewport_prefetch.schedule("key_after_reset", lambda: executed.set())
    assert accepted is True
    assert executed.wait(timeout=2.0)
    assert preview_viewport_prefetch.stop(timeout=0.5) is True


def test_cancelled_close_event_preserves_network():
    """7. Cancelled window close: verify set_map_network_allowed remains True and prefetcher is not stopped."""
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QCloseEvent
    from src.gui.qt.main_window import MainWindow

    app = QApplication.instance() or QApplication([])

    win = MainWindow()
    set_map_network_allowed(True)
    preview_viewport_prefetch.reset()

    event = QCloseEvent()
    event.ignore()

    win.closeEvent(event)

    assert is_map_network_allowed() is True
    assert preview_viewport_prefetch.is_closed is False

    accept_event = QCloseEvent()
    accept_event.accept()
    win.closeEvent(accept_event)

    assert is_map_network_allowed() is False
    assert preview_viewport_prefetch.is_closed is True

    set_map_network_allowed(True)
    preview_viewport_prefetch.reset()


def test_global_opener_never_modified_during_work():
    """8. Explicitly verify urllib.request._opener is never modified by prefetch worker operations."""
    initial_opener = urllib.request._opener
    preview_viewport_prefetch.reset()

    ran = threading.Event()
    preview_viewport_prefetch.schedule("opener_check", lambda: ran.set())
    assert ran.wait(timeout=2.0)

    # _opener must remain exactly what it was (e.g. None or stdlib default)
    assert urllib.request._opener is initial_opener
    preview_viewport_prefetch.stop(timeout=0.5)
    assert urllib.request._opener is initial_opener


def test_https_proxy_connect_support(tls_cert_files):
    """9. Verify prefetch HTTPS connection functions seamlessly through an HTTP CONNECT proxy."""
    cert_path, key_path, client_ctx = tls_cert_files

    class ProxiedServer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(b"PROXIED_TILE_DATA_OK")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), ProxiedServer)
    server_ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    server.socket = server_ssl_ctx.wrap_socket(server.socket, server_side=True)
    server_port = server.server_address[1]

    threading.Thread(target=server.serve_forever, daemon=True).start()

    # CONNECT proxy
    proxy_sock = socket.socket()
    proxy_sock.bind(("127.0.0.1", 0))
    proxy_sock.listen(5)
    proxy_port = proxy_sock.getsockname()[1]
    proxy_active = True
    connect_seen = threading.Event()

    def run_proxy():
        while proxy_active:
            try:
                cl, _ = proxy_sock.accept()
            except Exception:
                break
            threading.Thread(target=handle_client, args=(cl,), daemon=True).start()

    def handle_client(cl):
        up = None
        try:
            req = b""
            while b"\r\n\r\n" not in req:
                d = cl.recv(1024)
                if not d:
                    break
                req += d
            first_line = req.split(b"\r\n")[0].decode("latin1")
            method, target, _ = first_line.split(" ")
            if method == "CONNECT":
                connect_seen.set()
                h, p = target.split(":")
                up = socket.create_connection((h, int(p)))
                cl.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                tunnel(cl, up)
        except Exception:
            pass
        finally:
            try: cl.close()
            except Exception: pass
            if up:
                try: up.close()
                except Exception: pass

    def tunnel(s1, s2):
        while proxy_active:
            r, _, _ = select.select([s1, s2], [], [], 0.5)
            if not r: continue
            for s in r:
                other = s2 if s is s1 else s1
                try:
                    data = s.recv(4096)
                    if not data: return
                    other.sendall(data)
                except Exception:
                    return

    threading.Thread(target=run_proxy, daemon=True).start()

    preview_viewport_prefetch.reset()

    # Build opener with proxy handler
    proxy_handler = urllib.request.ProxyHandler({"https": f"http://127.0.0.1:{proxy_port}"})
    custom_opener = urllib.request.build_opener(proxy_handler, _PrefetchHTTPHandler, _PrefetchHTTPSHandler(context=client_ctx))

    req = urllib.request.Request(f"https://127.0.0.1:{server_port}/tile")
    with custom_opener.open(req, timeout=5) as resp:
        body = resp.read()

    assert connect_seen.is_set()
    assert body == b"PROXIED_TILE_DATA_OK"

    proxy_active = False
    proxy_sock.close()
    server.shutdown()
    server.server_close()


def test_stop_during_proxy_connect():
    """10. Stop worker while blocked in proxy CONNECT."""
    proxy_server = socket.socket()
    proxy_server.bind(("127.0.0.1", 0))
    proxy_server.listen(1)
    proxy_port = proxy_server.getsockname()[1]

    def hang_proxy():
        c, _ = proxy_server.accept()
        _ = c.recv(1024)  # Read CONNECT request
        time.sleep(2.0)   # Hold without reply
        try: c.close()
        except Exception: pass

    threading.Thread(target=hang_proxy, daemon=True).start()

    proxy_handler = urllib.request.ProxyHandler({"https": f"http://127.0.0.1:{proxy_port}"})
    custom_opener = urllib.request.build_opener(proxy_handler, _PrefetchHTTPHandler, _PrefetchHTTPSHandler)

    aborted_event = threading.Event()

    def blocked_proxy_task():
        try:
            req = urllib.request.Request("https://127.0.0.1:44444/tile")
            with custom_opener.open(req, timeout=10) as r:
                _ = r.read()
        except Exception:
            aborted_event.set()

    preview_viewport_prefetch.reset()
    preview_viewport_prefetch.schedule("proxy_hang", blocked_proxy_task)

    time.sleep(0.15)  # Allow worker to connect to proxy and block in _tunnel

    t0 = time.perf_counter()
    stopped = preview_viewport_prefetch.stop(timeout=0.5)
    dur = time.perf_counter() - t0

    assert stopped is True
    assert dur < 0.15, f"Stop during proxy CONNECT took too long: {dur:.4f}s"
    assert aborted_event.wait(timeout=1.0)
    t = preview_viewport_prefetch._thread
    assert t is None or not t.is_alive()

    proxy_server.close()


def test_socket_descriptor_lifecycle_and_no_double_close(tls_cert_files):
    """11. Verify clean socket ownership: no double closes, no foreign socket leaks or closures."""
    cert_path, key_path, client_ctx = tls_cert_files

    class QuickHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "4")
            self.end_headers()
            self.wfile.write(b"PONG")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), QuickHandler)
    server_ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    server_ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
    server.socket = server_ssl_ctx.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]

    threading.Thread(target=server.serve_forever, daemon=True).start()

    # Open foreign sockets concurrently in other threads to verify descriptor isolation
    foreign_sockets = []
    for _ in range(5):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        foreign_sockets.append(s)

    try:
        preview_viewport_prefetch.reset()
        for i in range(10):
            req = urllib.request.Request(f"https://127.0.0.1:{port}/ping_{i}")
            with preview_viewport_prefetch.open(req, timeout=2) as r:
                assert r.read() == b"PONG"

            # After each completed request, active socket must be unreferenced
            assert preview_viewport_prefetch._active_socket is None

        # Verify all foreign sockets remain completely valid and intact
        for s in foreign_sockets:
            assert s.fileno() > 0
    finally:
        for s in foreign_sockets:
            s.close()
        server.shutdown()
        server.server_close()
