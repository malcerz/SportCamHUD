"""Controlled safety and isolation tests for socket/SSL handling in map prefetcher."""

import datetime
import http.server
import os
import pathlib
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request
import pytest

from cryptography import x509
from cryptography.x509.oid import NameOID
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from src.gui.map_viewport_prefetch import preview_viewport_prefetch
from src.moving_map import set_map_network_allowed, is_map_network_allowed


@pytest.fixture(scope="module")
def tls_cert_files(tmp_path_factory):
    """Generate self-signed certificate and key for local HTTPS tests."""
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
    """Verify socket.create_connection and ssl.SSLContext.wrap_socket are pristine stdlib functions."""
    import socket
    import ssl
    # Builtin functions and methods should not be custom prefetch functions
    assert "create_connection" in str(socket.create_connection)
    assert "_tracked" not in socket.create_connection.__name__
    assert "_tracked" not in ssl.SSLContext.wrap_socket.__name__
    assert urllib.request.HTTPHandler.__name__ == "HTTPHandler"
    assert urllib.request.HTTPSHandler.__name__ == "HTTPSHandler"


def test_concurrent_prefetch_and_other_https(tls_cert_files):
    """1. Prefetcher downloads tile, while Thread 2 concurrently executes an HTTPS connection."""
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
            with urllib.request.urlopen(req, timeout=5) as r:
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
                # Slow prefetch endpoint
                time.sleep(0.4)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"prefetch_data")
            else:
                # Other thread endpoint completes after prefetch stop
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
            with urllib.request.urlopen(req, timeout=5) as r:
                _ = r.read()
        except Exception:
            pass

    preview_viewport_prefetch.reset()
    preview_viewport_prefetch.schedule("slow_task", slow_prefetch_task)

    t2 = threading.Thread(target=other_thread_task, name="Worker-IndependentHTTPS")
    t2.start()

    # Wait until prefetch has started connecting
    time.sleep(0.1)

    # Stop prefetch while both connections are in flight
    t0 = time.perf_counter()
    stopped = preview_viewport_prefetch.stop(timeout=0.5)
    dur = time.perf_counter() - t0
    assert stopped is True
    assert dur < 0.5

    # Verify that Thread 2 finishes successfully despite prefetch stop!
    t2.join(timeout=3.0)
    server.shutdown()
    server.server_close()

    assert thread2_result.get("status") == 200
    assert thread2_result.get("data") == b"other_thread_data"
    assert "error" not in thread2_result


def test_stop_during_tls_handshake():
    """3. Stop worker while blocked in TLS handshake."""
    # Server accepts TCP connection but never sends TLS ServerHello
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    aborted_cleanly = threading.Event()

    def handshake_task():
        try:
            urllib.request.urlopen(f"https://127.0.0.1:{port}/tile", timeout=10)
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

    # Raw socket server completing TLS handshake then stalling on send
    raw_server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    raw_server.bind(("127.0.0.1", 0))
    raw_server.listen(1)
    port = raw_server.getsockname()[1]

    def server_side():
        raw_conn, _ = raw_server.accept()
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)
        ssl_conn = ctx.wrap_socket(raw_conn, server_side=True)
        # Read request line
        _ = ssl_conn.recv(1024)
        # Send headers with Content-Length: 1000, then hold without sending body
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
            with urllib.request.urlopen(req, timeout=10) as r:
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

    # Stop it
    stopped = preview_viewport_prefetch.stop(timeout=0.5)
    assert stopped is True
    assert preview_viewport_prefetch.is_closed is True

    # schedule() must reject while closed
    accepted = preview_viewport_prefetch.schedule("key_after_stop", lambda: None)
    assert accepted is False

    # Reset allows new tasks to run normally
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

    # Create close event and ignore it (simulating user cancel)
    event = QCloseEvent()
    event.ignore()

    # Call closeEvent
    win.closeEvent(event)

    # Verify that network remains enabled and prefetch is not closed
    assert is_map_network_allowed() is True
    assert preview_viewport_prefetch.is_closed is False

    # Verify that if accepted, network is disabled and prefetch is stopped
    accept_event = QCloseEvent()
    accept_event.accept()
    win.closeEvent(accept_event)

    assert is_map_network_allowed() is False
    assert preview_viewport_prefetch.is_closed is True

    # Restore for following tests
    set_map_network_allowed(True)
    preview_viewport_prefetch.reset()
