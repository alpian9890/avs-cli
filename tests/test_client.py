import gzip
import http.server
import socket
import ssl
import threading
from unittest import mock

from helpers import TemporaryUser
from aviso.client import Client
from aviso.errors import NetworkError, UnexpectedResponse
from aviso.stores.usage import UsageStore
from aviso.telemetry import UsageTracker
from aviso.transport import CountingHTTPConnection, DNSCache, FastHTTPSConnection, PersistentTransport
from aviso.ui.progress import Progress


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.server.counts[self.path] = self.server.counts.get(self.path, 0) + 1
        data, status = b"fixture response", 200
        if self.path == "/retry" and self.server.counts[self.path] == 1:
            status = 503
        if self.path in ("/redirect", "/external"):
            self.send_response(302)
            self.send_header("Location", "/gzip" if self.path == "/redirect" else "https://outside.invalid/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(status)
        if self.path == "/gzip":
            data = gzip.compress(b"fixture response" * 100, mtime=0)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", "100" if self.path == "/truncated" else str(len(data)))
        self.end_headers()
        if self.path == "/truncated":
            self.wfile.write(b"abc")
            self.close_connection = True
        else:
            self.wfile.write(data)

    def do_POST(self):
        self.server.posts += 1
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/capture":
            self.server.captured_referer = self.headers.get("Referer")
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.close_connection = True  # Result is intentionally uncertain; never retry it.


class ClientTests(TemporaryUser):
    def setUp(self):
        super().setUp()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.counts, self.server.posts = {}, 0
        self.worker = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.worker.start()
        self.addCleanup(self.shutdown)
        self.connections = []

        def factory(host, port):
            connection = CountingHTTPConnection(host, port, timeout=1)
            self.connections.append(connection)
            return connection

        self.settings.http["retry_backoff_seconds"] = 0
        self.store = UsageStore(self.paths)
        self.tracker = UsageTracker(self.store, "status")
        self.progress = Progress(self.settings, quiet=True)
        self.transport = PersistentTransport(self.settings.http, connection_factory=factory)
        self.client = Client(self.settings, self.tracker, self.progress, transport=self.transport,
                             origin=f"http://127.0.0.1:{self.server.server_port}")
        self.addCleanup(self.client.close)

    def shutdown(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join(timeout=2)

    def test_actual_connection_reuse_and_compressed_traffic(self):
        first = self.client.request("/gzip")
        second = self.client.request("/gzip")
        self.assertEqual(first.body, b"fixture response" * 100)
        self.assertEqual(first.body, second.body)
        self.assertEqual(len(self.connections), 1)
        summary = self.tracker.summary()
        self.assertEqual(summary["requests"], 2)
        self.assertGreater(summary["bytes_sent"], 0)
        self.assertLess(summary["bytes_received"], len(first.body))
        self.assertEqual(self.store.report()["totals"]["requests"], 2)

    def test_redirects_and_retry_are_each_counted_once(self):
        response = self.client.request("/redirect")
        self.assertEqual(response.status, 200)
        self.assertEqual(self.tracker.summary()["requests"], 2)
        self.assertEqual(self.tracker.summary()["redirects"], 1)
        self.client.request("/retry")
        self.assertEqual(self.server.counts["/retry"], 2)
        totals = self.tracker.summary()
        self.assertEqual(totals["requests"], 4)
        self.assertEqual(totals["retries"], 1)
        self.assertEqual(totals["http_errors"], 1)
        self.tracker.flush()
        self.assertEqual(self.store.report()["totals"]["requests"], 4)

    def test_post_is_not_replayed_after_disconnect(self):
        self.settings.http["get_retries"] = 2
        with self.assertRaises(NetworkError):
            self.client.request("/post", data={"password": "fixture only"})
        self.assertEqual(self.server.posts, 1)
        self.assertEqual(self.tracker.summary()["requests"], 1)
        self.assertGreater(self.tracker.summary()["bytes_sent"], len("password=fixture+only"))

    def test_verification_referer_remains_same_origin(self):
        self.client.request("/capture", data={"func": "2fa", "code": "fixture"}, referer="/2fa")
        self.assertEqual(self.server.captured_referer, self.client.origin + "/2fa")
        with self.assertRaises(UnexpectedResponse):
            self.client.request("/capture", data={"func": "2fa"}, referer="https://outside.invalid/")
        self.assertEqual(self.server.posts, 1)

    def test_partial_response_is_recorded_and_connection_discarded(self):
        self.settings.http["get_retries"] = 0
        with self.assertRaises(NetworkError):
            self.client.request("/truncated")
        summary = self.tracker.summary()
        self.assertEqual(summary["partial_measurements"], 1)
        self.assertGreater(summary["bytes_received"], 3)
        self.client.request("/gzip")
        self.assertEqual(len(self.connections), 2)

    def test_external_redirect_is_not_followed(self):
        with self.assertRaises(UnexpectedResponse):
            self.client.request("/external")
        self.assertEqual(self.tracker.summary()["requests"], 1)

    def test_mutating_get_is_not_replayed_and_location_can_be_inspected(self):
        response = self.client.request("/retry", replay_safe=False)
        self.assertEqual(response.status, 503)
        self.assertEqual(self.server.counts["/retry"], 1)
        response = self.client.request("/external", replay_safe=False, follow_redirects=False)
        self.assertEqual(response.status, 302)
        self.assertEqual(response.header("location"), "https://outside.invalid/")
        self.assertEqual(self.tracker.summary()["requests"], 2)

    def test_expired_pool_entry_opens_new_connection(self):
        self.client.request("/gzip")
        self.settings.http["keep_alive_idle_seconds"] = 0
        self.client.request("/gzip")
        self.assertEqual(len(self.connections), 2)


class ResolverTests(TemporaryUser):
    def test_dns_cache_and_expiry(self):
        cache = DNSCache(300)
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with mock.patch("socket.getaddrinfo", return_value=addresses) as resolver:
            cache.resolve("fixture.invalid", 443, socket.AF_INET)
            cache.resolve("fixture.invalid", 443, socket.AF_INET)
            self.assertEqual(resolver.call_count, 1)
            cache.invalidate("fixture.invalid", 443, socket.AF_INET)
            cache.resolve("fixture.invalid", 443, socket.AF_INET)
            self.assertEqual(resolver.call_count, 2)

    def test_ipv4_failure_falls_back_and_uses_hostname_for_tls(self):
        cache, context = mock.Mock(), mock.Mock()
        cache.resolve.side_effect = [
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))],
            [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", 443, 0, 0))],
        ]
        first, second = mock.Mock(), mock.Mock()
        first.connect.side_effect = OSError("unreachable")
        connection = FastHTTPSConnection("fixture.invalid", 443, self.settings.http, cache, context)
        with mock.patch("socket.socket", side_effect=[first, second]):
            connection.connect()
        self.assertEqual([c.args[2] for c in cache.resolve.call_args_list], [socket.AF_INET, socket.AF_INET6])
        context.wrap_socket.assert_called_once_with(second, server_hostname="fixture.invalid")
        first.close.assert_called_once()
        self.assertLess(first.settimeout.call_args.args[0], self.settings.http["connect_timeout_seconds"])

    def test_bad_certificate_is_not_retried_over_ipv6(self):
        cache, context = mock.Mock(), mock.Mock()
        cache.resolve.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        context.wrap_socket.side_effect = ssl.SSLCertVerificationError("bad certificate")
        connection = FastHTTPSConnection("fixture.invalid", 443, self.settings.http, cache, context)
        with mock.patch("socket.socket", return_value=mock.Mock()):
            with self.assertRaises(ssl.SSLCertVerificationError):
                connection.connect()
        self.assertEqual(cache.resolve.call_count, 1)
