"""A connection that never finishes its TLS handshake must not stop the server answering others."""
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import ecoz_tls_server  # noqa: E402


class Hello(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"hi"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class TLSServerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        cert, key = Path(self.dir.name) / "c.pem", Path(self.dir.name) / "k.pem"
        try:
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                            "-subj", "/CN=test", "-keyout", str(key), "-out", str(cert)],
                           check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("openssl not available")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        self.server = ecoz_tls_server.TLSServer(("127.0.0.1", 0), Hello, ctx)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.dir.cleanup()

    def get(self):
        client = ssl.create_default_context()
        client.check_hostname, client.verify_mode = False, ssl.CERT_NONE
        with socket.create_connection(self.server.server_address, timeout=5) as raw:
            with client.wrap_socket(raw) as tls:
                tls.sendall(b"GET / HTTP/1.0\r\n\r\n")
                return b"".join(iter(lambda: tls.recv(4096), b""))

    def test_silent_connections_do_not_block_others(self):
        silent = [socket.create_connection(self.server.server_address) for _ in range(8)]
        try:
            self.assertTrue(self.get().endswith(b"hi"))
        finally:
            for s in silent:
                s.close()

    def test_plain_http_is_dropped_without_harm(self):
        with socket.create_connection(self.server.server_address, timeout=5) as raw:
            raw.sendall(b"GET / HTTP/1.0\r\n\r\n")
            try:
                raw.recv(100)
            except ConnectionResetError:  # refused as not TLS: fine
                pass
        self.assertTrue(self.get().endswith(b"hi"))


if __name__ == "__main__":
    unittest.main()
