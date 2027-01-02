import json
import os
from unittest import mock

from helpers import ACCOUNT, LOGIN, MFA, TemporaryUser, cookie_jar
from aviso.client import Response
from aviso.errors import AuthenticationRequired, UnexpectedResponse
from aviso.parsers.account import parse_account
from aviso.parsers.auth import auth_reply
from aviso.services.account import account_status
from aviso.services.auth import AuthService
from aviso.stores.credentials import read_credentials
from aviso.stores.session import SessionStore


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.paths = []
        self.jar = cookie_jar()

    def request(self, path, **_kwargs):
        self.paths.append(path)
        expected, value = self.replies.pop(0)
        if expected != path:
            raise AssertionError((path, expected))
        return Response(200, value.encode(), "https://aviso.bz" + path)


def reply(route):
    return json.dumps({"status": True, "code": f"location.replace('{route}');error_start('display only');"})


class AuthTests(TemporaryUser):
    def setUp(self):
        super().setUp()
        environment = mock.patch.dict(os.environ, {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def test_parse_main_balance_and_nested_rank(self):
        account = parse_account(ACCOUNT)
        self.assertEqual(account["id"], 1234567)
        self.assertEqual(account["balance"], "0.21")
        self.assertEqual(account["rank"], "Стажер")
        with self.assertRaises(AuthenticationRequired):
            parse_account(LOGIN)
        with self.assertRaises(UnexpectedResponse):
            parse_account(ACCOUNT.replace('id="new-money-ballans"', 'id="changed"'))

    def test_server_code_is_only_data_and_redirects_are_allowlisted(self):
        for route in ("https://outside.invalid/", "/tasks?token=fixture", "/unsupported"):
            with self.assertRaises(UnexpectedResponse):
                auth_reply(reply(route).encode())
        with self.assertRaises(UnexpectedResponse):
            auth_reply(json.dumps({"status": True, "code": "__import__('os').system('never execute')"}).encode())
        self.assertEqual(auth_reply(reply("2fa").encode()), "/2fa")

    def test_pending_verification_then_active_session_without_password_storage(self):
        client = FakeClient([("/login", LOGIN), ("/ajax/log_reg.php", reply("2fa")), ("/2fa", MFA),
                             ("/2fa", MFA), ("/ajax/log_reg.php", reply("/tasks")), ("/", ACCOUNT)])
        service = AuthService(self.settings, client)
        result = service.start("fixture@example.invalid", "fixture-password")
        self.assertTrue(result["verification_required"])
        self.assertFalse((self.paths.data / "cookies.txt").exists())
        result = service.verify("fixture-code")
        self.assertEqual(result["account"]["id"], 1234567)
        self.assertFalse((self.paths.data / "pending-cookies.txt").exists())
        self.assertEqual(read_credentials(self.paths)["AVISO_PASSWORD"], "")
        _, metadata = SessionStore(self.paths).load(self.settings.user_agent)
        self.assertEqual(metadata["email_source"], "login")
        self.assertNotIn("fixture-code", "".join(p.read_text() for p in self.paths.data.glob("*.json")))

    def test_failed_new_login_preserves_old_account(self):
        store = SessionStore(self.paths)
        store.save(cookie_jar("previous-session"), {"id": 1234567, "auth_user_agent": self.settings.user_agent})
        client = FakeClient([("/login", LOGIN), ("/ajax/log_reg.php", json.dumps({"status": False, "code": "error_start('denied')"}))])
        with self.assertRaises(AuthenticationRequired):
            AuthService(self.settings, client).start("other@example.invalid", "fixture-password")
        jar, metadata = store.load(self.settings.user_agent)
        self.assertEqual(next(iter(jar)).value, "previous-session")

    def test_status_rejects_account_mismatch_and_ua_before_request(self):
        store = SessionStore(self.paths)
        store.save(cookie_jar(), {"id": 7654321, "auth_user_agent": self.settings.user_agent,
                                  "email": "other@example.invalid", "email_source": "login"})
        with self.assertRaises(AuthenticationRequired):
            account_status(self.settings, FakeClient([("/", ACCOUNT)]))
        store.save(cookie_jar(), {"id": 1234567, "auth_user_agent": "different-UA"})
        untouched = FakeClient([])
        with self.assertRaises(AuthenticationRequired):
            account_status(self.settings, untouched)
        self.assertEqual(untouched.paths, [])

    def test_optional_password_only_saved_after_verified_login(self):
        client = FakeClient([("/login", LOGIN), ("/ajax/log_reg.php", reply("/tasks")), ("/", ACCOUNT)])
        result = AuthService(self.settings, client).start("fixture@example.invalid", "fixture-password", save_password=True)
        self.assertTrue(result["password_saved"])
        self.assertEqual(read_credentials(self.paths)["AVISO_PASSWORD"], "fixture-password")
