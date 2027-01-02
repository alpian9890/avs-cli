import io
import socket
from email.message import Message
from unittest import mock

from helpers import TemporaryUser, cookie_jar
from aviso.errors import UnexpectedResponse
from aviso.services.task_visit import TargetClient
from aviso.stores.usage import UsageStore
from aviso.telemetry import UsageTracker
from aviso.ui.progress import Progress
from aviso.ui.task_progress import TaskProgress


class Response:
    reason = "OK"

    def __init__(self, status=200, *, location=None, size=8192):
        self.status, self.length = status, size
        self.headers = Message()
        self.headers["Content-Type"] = "text/html"
        self.headers["Content-Length"] = str(size)
        if location:
            self.headers["Location"] = location
        self.read_amounts = []

    def getheader(self, name):
        return self.headers.get(name)

    def read(self, size):
        self.read_amounts.append(size)
        count = min(size, self.length)
        self.length -= count
        return b"x" * count


class Connection:
    sock = None

    def __init__(self, response):
        self.response, self.sent, self.closed, self.headers = response, 0, False, {}

    def request(self, method, path, headers):
        self.method, self.path, self.headers = method, path, headers
        self.sent = 120

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


class TTY(io.StringIO):
    @property
    def encoding(self):
        return "utf-8"

    def isatty(self):
        return True


class TaskVisitTests(TemporaryUser):
    def client(self, replies):
        self.connections = []
        def connect(parsed):
            connection = Connection(replies.pop(0))
            self.connections.append(connection)
            return connection
        self.tracker = UsageTracker(UsageStore(self.paths), "start")
        self.progress = Progress(self.settings, stream=io.StringIO(), quiet=True)
        return TargetClient(self.settings, self.tracker, self.progress, cookie_jar(), connection_factory=connect)

    def test_direct_target_cookie_isolation_body_limit_and_accounting(self):
        reply = Response()
        client = self.client([reply])
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 80))]
        with mock.patch("socket.getaddrinfo", return_value=public):
            result = client.touch("https://href.li/?http://target.example/page")
        self.assertTrue(result.ok)
        self.assertEqual(self.connections[0].path, "/page")
        self.assertEqual(reply.read_amounts, [1024])
        self.assertTrue(self.connections[0].closed)
        self.assertNotIn("Cookie", self.connections[0].headers)
        self.assertNotIn("Authorization", self.connections[0].headers)
        self.assertNotIn("Referer", self.connections[0].headers)
        self.assertEqual(self.tracker.summary()["requests"], 1)
        self.assertEqual(self.tracker.summary()["bytes_sent"], 120)
        self.assertGreater(self.tracker.summary()["bytes_received"], 1024)
        self.assertEqual(self.tracker.summary()["partial_measurements"], 1)
        self.assertEqual(self.tracker.store.report()["totals"]["requests"], 1)

    def test_private_target_and_redirect_rejected_before_connection(self):
        client = self.client([Response(301, location="http://127.0.0.1/private")])
        def addresses(host, port, family, kind):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1" if host == "127.0.0.1" else "8.8.8.8", port))]
        with mock.patch("socket.getaddrinfo", side_effect=addresses):
            with self.assertRaises(UnexpectedResponse):
                client.touch("https://target.example/")
        self.assertEqual(len(self.connections), 1)
        self.assertTrue(self.connections[0].closed)
        self.assertEqual(self.tracker.summary()["requests"], 1)

    def test_account_cookie_in_target_url_is_not_disclosed(self):
        client = self.client([])
        with mock.patch("socket.getaddrinfo", side_effect=AssertionError("must not resolve")):
            with self.assertRaises(UnexpectedResponse):
                client.touch("https://target.example/?session=test-session-not-a-real-credential")
        self.assertFalse(self.connections)

    def test_timer_repaints_same_row_and_does_not_leave_spinner_running(self):
        output = TTY()
        with mock.patch.dict("os.environ", {"TERM": "xterm"}, clear=True):
            progress = Progress(self.settings, stream=output)
        ui = TaskProgress(progress)
        for elapsed in (0, 1, 15, 30):
            ui.tick("Durasi tugas", elapsed, 30)
        self.assertNotIn("\n", output.getvalue())
        self.assertIn("100%", output.getvalue())
        self.assertFalse(progress.active)
        ui.clear()

    def test_resource_and_redirect_requests_are_each_counted_once(self):
        client = self.client([Response(301, location="https://target.example/next", size=0), Response(size=100)])
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]
        with mock.patch("socket.getaddrinfo", return_value=public):
            result = client.touch("http://target.example/", resource=True)
        self.assertEqual(result.statuses, (301, 200))
        self.assertEqual(self.tracker.summary()["requests"], 2)
        self.assertEqual(self.tracker.summary()["redirects"], 1)
        self.assertTrue(all(c.closed for c in self.connections))
