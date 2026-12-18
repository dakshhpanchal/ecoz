"""The HTTPS server, with each TLS handshake on its connection's own thread.

Wrapping the listening socket would run every handshake inside accept(), on the one thread that
accepts: a phone that opens a connection and then vanishes (the laptop went to sleep, the Wi-Fi
changed) never sends its hello, and the server blocks there with no timeout, refusing everyone
else for hours. Here accept() only accepts, and the handshake runs on the request's thread with a
time limit.
"""
import socket
from http.server import ThreadingHTTPServer

HANDSHAKE_TIMEOUT = 10  # seconds a new connection gets to finish its TLS handshake


class TLSServer(ThreadingHTTPServer):
    def __init__(self, address, handler, context):
        self.context = context
        super().__init__(address, handler)

    def finish_request(self, request, client_address):
        request.settimeout(HANDSHAKE_TIMEOUT)
        try:
            tls = self.context.wrap_socket(request, server_side=True)
        except (OSError, ValueError):  # timed out, not TLS, or gone: only this connection is lost
            return
        tls.settimeout(None)
        try:
            super().finish_request(tls, client_address)
        finally:
            try:
                tls.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            tls.close()
