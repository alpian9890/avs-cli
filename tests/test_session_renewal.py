import io
import json
import os
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from unittest import mock

from helpers import ACCOUNT, LOGIN, MFA, TemporaryUser, cookie_jar
from aviso.cli.main import main
from aviso.client import Response
from aviso.errors import AuthenticationRequired, SessionExpired, VerificationRequired
from aviso.services.account import account_status
from aviso.stores.credentials import save_credentials
from aviso.stores.session import SessionStore


def reply(route):
    return json.dumps({"status": True, "code": f"location.replace('{route}');"})


class RenewalClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls, self.login_started_empty = [], []
        self.jar = cookie_jar()

    def request(self, path, **kwargs):
        self.calls.append((path, kwargs))
        expected, body = self.replies.pop(0)
        if expected != path:
            raise AssertionError((path, expected))
        if path == "/ajax/log_reg.php":
            if kwargs["data"]["func"] == "login":
                self.login_started_empty.append(not any(self.jar))
            self.jar = cookie_jar("fixture-renewed-session")
        return body if isinstance(body, Response) else Response(200, body.encode(), "https://aviso.bz" + path)

    def close(self):
        pass


class SessionRenewalTests(TemporaryUser):
    email, password = "fixture@example.invalid", "fixture-only-password"

    def setUp(self):
        super().setUp()
        environment = mock.patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def active(self, *, expired=False):
        jar = cookie_jar("fixture-previous-session")
        if expired:
            for cookie in jar:
                cookie.expires = int(time.time()) - 60
        SessionStore(self.paths).save(jar, {"id": 1234567, "auth_user_agent": self.settings.user_agent,
                                          "email": self.email, "email_source": "login"})

    def environment(self):
        os.environ.update(AVISO_EMAIL=self.email, AVISO_PASSWORD=self.password)

    def login_responses(self):
        return [("/login", LOGIN), ("/ajax/log_reg.php", reply("/tasks")), ("/", ACCOUNT)]

    def test_active_status_reuses_session_without_login(self):
        self.active()
        client = RenewalClient([("/", ACCOUNT)])
        self.assertEqual(account_status(self.settings, client)["id"], 1234567)
        self.assertEqual([p for p, _ in client.calls], ["/"])

    def test_expired_status_uses_linux_pair_without_rewriting_stored_password(self):
        self.active()
        save_credentials(self.paths, self.email, "fixture-stored-password")
        original = (self.paths.data / "env").read_bytes()
        self.environment()
        client = RenewalClient([("/", LOGIN), *self.login_responses(), ("/", ACCOUNT)])
        self.assertEqual(account_status(self.settings, client)["id"], 1234567)
        posts = [kw["data"] for p, kw in client.calls if p == "/ajax/log_reg.php"]
        self.assertEqual(len(posts), 1)
        self.assertEqual(posts[0]["password"], self.password)
        self.assertEqual(client.login_started_empty, [True])
        self.assertEqual((self.paths.data / "env").read_bytes(), original)

    def test_missing_session_uses_file_credentials_and_keeps_them_for_next_expiry(self):
        save_credentials(self.paths, self.email, self.password)
        original = (self.paths.data / "env").read_bytes()
        for responses in ([*self.login_responses(), ("/", ACCOUNT)],
                          [("/", LOGIN), *self.login_responses(), ("/", ACCOUNT)]):
            client = RenewalClient(responses)
            self.assertEqual(account_status(self.settings, client)["id"], 1234567)
            self.assertEqual((self.paths.data / "env").read_bytes(), original)

    def test_missing_credentials_does_not_send_any_request(self):
        client = RenewalClient([])
        with self.assertRaises(SessionExpired):
            account_status(self.settings, client)
        self.assertEqual(client.calls, [])

    def test_expired_cookie_is_renewed_before_account_request(self):
        self.active(expired=True)
        self.environment()
        client = RenewalClient([*self.login_responses(), ("/", ACCOUNT)])
        account_status(self.settings, client)
        self.assertEqual(client.calls[0][0], "/login")

    def test_rejected_credentials_attempt_login_once_and_keep_previous_session(self):
        self.active()
        self.environment()
        original = {name: (self.paths.data / name).read_bytes() for name in ("account.json", "cookies.txt")}
        denied = json.dumps({"status": False, "code": "error_start('denied');"})
        client = RenewalClient([("/", LOGIN), ("/login", LOGIN), ("/ajax/log_reg.php", denied)])
        with self.assertRaises(AuthenticationRequired):
            account_status(self.settings, client)
        self.assertEqual(sum(p == "/ajax/log_reg.php" for p, _ in client.calls), 1)
        for name, content in original.items():
            self.assertEqual((self.paths.data / name).read_bytes(), content)

    def test_logged_out_response_after_successful_login_does_not_loop(self):
        self.active()
        self.environment()
        client = RenewalClient([("/", LOGIN), *self.login_responses(), ("/", LOGIN)])
        with self.assertRaises(SessionExpired):
            account_status(self.settings, client)
        self.assertEqual(sum(p == "/ajax/log_reg.php" for p, _ in client.calls), 1)

    def test_forbidden_response_without_login_form_does_not_trigger_relogin(self):
        self.active()
        self.environment()
        forbidden = Response(403, b"Access denied", "https://aviso.bz/")
        client = RenewalClient([("/", forbidden)])
        with self.assertRaises(AuthenticationRequired):
            account_status(self.settings, client)
        self.assertEqual([p for p, _ in client.calls], ["/"])

    def test_renewal_to_another_account_is_not_committed(self):
        self.active()
        self.environment()
        original = {name: (self.paths.data / name).read_bytes() for name in ("account.json", "cookies.txt")}
        wrong = ACCOUNT.replace("1234567", "7654321")
        client = RenewalClient([("/", LOGIN), ("/login", LOGIN),
                                ("/ajax/log_reg.php", reply("/tasks")), ("/", wrong)])
        with self.assertRaises(AuthenticationRequired):
            account_status(self.settings, client)
        for name, content in original.items():
            self.assertEqual((self.paths.data / name).read_bytes(), content)

    def test_pending_automatic_verification_resumes_without_resending_login(self):
        self.active()
        save_credentials(self.paths, self.email, self.password)
        original = (self.paths.data / "env").read_bytes()
        client = RenewalClient([("/", LOGIN), ("/login", LOGIN),
                                ("/ajax/log_reg.php", reply("/2fa")), ("/2fa", MFA)])
        with self.assertRaises(VerificationRequired):
            account_status(self.settings, client)
        pending_before = (self.paths.data / "pending-login.json").read_bytes()
        waiting = RenewalClient([("/", LOGIN)])
        with self.assertRaises(VerificationRequired):
            account_status(self.settings, waiting)
        self.assertEqual([p for p, _ in waiting.calls], ["/"])
        self.assertEqual((self.paths.data / "pending-login.json").read_bytes(), pending_before)
        os.environ["AVISO_2FA_CODE"] = "fixture-verification-code"
        resumed = RenewalClient([("/", LOGIN), ("/2fa", MFA),
                                 ("/ajax/log_reg.php", reply("/tasks")), ("/", ACCOUNT), ("/", ACCOUNT)])
        self.assertEqual(account_status(self.settings, resumed)["id"], 1234567)
        self.assertNotIn("/login", [p for p, _ in resumed.calls])
        self.assertEqual((self.paths.data / "env").read_bytes(), original)
        self.assertFalse((self.paths.data / "pending-login.json").exists())
        for path in self.paths.data.glob("*.json"):
            self.assertNotIn(os.environ["AVISO_2FA_CODE"], path.read_text())

    def test_wrong_account_after_pending_verification_does_not_replace_session(self):
        self.active()
        self.environment()
        original = {name: (self.paths.data / name).read_bytes() for name in ("account.json", "cookies.txt")}
        SessionStore(self.paths).save(cookie_jar("fixture-pending-session"), {
            "email": self.email, "auth_user_agent": self.settings.user_agent,
            "persist_credentials": False, "expected_account_id": 1234567,
            "created_at": datetime.now(timezone.utc).isoformat()}, pending=True)
        os.environ["AVISO_2FA_CODE"] = "fixture-verification-code"
        wrong = ACCOUNT.replace("1234567", "7654321")
        client = RenewalClient([("/", LOGIN), ("/2fa", MFA),
                                ("/ajax/log_reg.php", reply("/tasks")), ("/", wrong)])
        with self.assertRaises(AuthenticationRequired):
            account_status(self.settings, client)
        for name, content in original.items():
            self.assertEqual((self.paths.data / name).read_bytes(), content)

    def test_status_cli_relogin_keeps_json_clean_and_password_private(self):
        self.active()
        self.environment()
        os.environ["HOME"] = str(self.home)
        client = RenewalClient([("/", LOGIN), *self.login_responses(), ("/", ACCOUNT)])
        output, error = io.StringIO(), io.StringIO()
        with mock.patch("aviso.cli.main.Client", return_value=client), \
                redirect_stdout(output), redirect_stderr(error):
            code = main(["status", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["account"]["id"], 1234567)
        self.assertEqual(error.getvalue(), "")
        self.assertNotIn(self.password, output.getvalue())
        self.assertNotIn(self.password, error.getvalue())
