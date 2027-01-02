import io
import json
import os
import stat
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from helpers import TemporaryUser
from aviso.cli.main import main
from aviso.stores.credentials import credential_pair, read_credentials, save_credentials
from aviso.utils.files import atomic_write


class CredentialEnvTests(TemporaryUser):
    def invoke(self, arguments, *, environment=None, interactive=False):
        output, error = io.StringIO(), io.StringIO()
        values = {"HOME": str(self.home), "TERM": "dumb", **(environment or {})}
        with mock.patch.dict(os.environ, values, clear=True), \
                mock.patch("sys.stdin.isatty", return_value=interactive), \
                redirect_stdout(output), redirect_stderr(error):
            code = main(arguments)
        return code, output.getvalue(), error.getvalue()

    def test_env_initializes_empty_private_defaults_without_http(self):
        with mock.patch("aviso.cli.main.Client", side_effect=AssertionError("env must stay local")):
            code, output, error = self.invoke(["env", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(error, "")
        result = json.loads(output)
        self.assertEqual(result["file"], str(self.paths.data / "env"))
        self.assertFalse(result["ready"])
        self.assertEqual(read_credentials(self.paths), {"AVISO_EMAIL": "", "AVISO_PASSWORD": ""})
        self.assertEqual(stat.S_IMODE((self.paths.data / "env").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.paths.data.stat().st_mode), 0o700)

    def test_text_and_json_mask_file_and_linux_values_without_copying_them(self):
        stored_email, stored_password = "stored@example.invalid", 'stored-sensitive-"\\\n-value'
        save_credentials(self.paths, stored_email, stored_password)
        original = (self.paths.data / "env").read_bytes()
        environment = {"AVISO_EMAIL": "linux@example.invalid", "AVISO_PASSWORD": "linux-sensitive-value"}
        with mock.patch("aviso.cli.main.Client", side_effect=AssertionError("env must stay local")):
            for arguments in (["env"], ["env", "--json"]):
                with self.subTest(arguments=arguments):
                    code, output, error = self.invoke(arguments, environment=environment)
                    self.assertEqual(code, 0)
                    for secret in (stored_email, stored_password, *environment.values()):
                        self.assertNotIn(secret, output + error)
                    self.assertIn("********", output)
        result = json.loads(output)
        for group in ("stored", "environment", "effective"):
            for field in result[group].values():
                self.assertTrue(field["is_set"])
                self.assertEqual(field["value"], "********")
        self.assertEqual(result["effective"]["AVISO_PASSWORD"]["source"], "environment")
        self.assertTrue(result["ready"])
        self.assertEqual((self.paths.data / "env").read_bytes(), original)

    def test_legacy_file_gets_missing_key_and_environment_is_not_persisted(self):
        atomic_write(self.paths.data / "env", b'AVISO_EMAIL="legacy@example.invalid"\n')
        code, output, _ = self.invoke(["env", "--json"], environment={
            "AVISO_EMAIL": "linux@example.invalid", "AVISO_PASSWORD": "linux-only-password"})
        self.assertEqual(code, 0)
        self.assertEqual(read_credentials(self.paths), {
            "AVISO_EMAIL": "legacy@example.invalid", "AVISO_PASSWORD": ""})
        self.assertFalse(json.loads(output)["stored"]["AVISO_PASSWORD"]["is_set"])
        self.assertTrue(json.loads(output)["ready"])

    def test_invalid_env_is_preserved_and_errors_are_redacted(self):
        original = b'AVISO_PASSWORD="sensitive-test-only"\ninvalid-sensitive-test-only\n'
        atomic_write(self.paths.data / "env", original)
        code, output, error = self.invoke(["env", "--json"])
        self.assertEqual(code, 2)
        self.assertNotIn("sensitive-test-only", output + error)
        self.assertEqual((self.paths.data / "env").read_bytes(), original)

    def test_env_refuses_symlink_without_changing_target(self):
        outside = self.home / "outside"
        outside.write_text('AVISO_EMAIL="outside@example.invalid"\n')
        self.paths.data.mkdir(mode=0o700)
        (self.paths.data / "env").symlink_to(outside)
        code, output, error = self.invoke(["env", "--json"])
        self.assertEqual(code, 1)
        self.assertNotIn("outside@example.invalid", output + error)
        self.assertEqual(outside.read_text(), 'AVISO_EMAIL="outside@example.invalid"\n')
        self.assertTrue((self.paths.data / "env").is_symlink())

    def test_credential_priority_and_account_binding(self):
        save_credentials(self.paths, "stored@example.invalid", "stored-password")
        environment = {"AVISO_EMAIL": "linux@example.invalid", "AVISO_PASSWORD": "linux-password"}
        self.assertEqual(credential_pair(self.paths, environment=environment),
                         ("linux@example.invalid", "linux-password"))
        self.assertEqual(credential_pair(self.paths, email="flag@example.invalid", password="flag-password",
                                         environment=environment), ("flag@example.invalid", "flag-password"))
        self.assertEqual(credential_pair(self.paths, email="other@example.invalid", environment=environment),
                         ("other@example.invalid", None))
        self.assertEqual(credential_pair(self.paths, environment={"AVISO_PASSWORD": "unpaired-password"}),
                         ("stored@example.invalid", "stored-password"))
        self.assertEqual(credential_pair(self.paths, environment={
            "AVISO_EMAIL": "stored@example.invalid", "AVISO_PASSWORD": ""}),
            ("stored@example.invalid", "stored-password"))

    def login(self, *, environment=None, prompts=None, interactive=True, arguments=None):
        with mock.patch("aviso.cli.main.Client"), \
                mock.patch("aviso.cli.main.AuthService") as service, \
                mock.patch("aviso.cli.main.refresh_default_version"), \
                mock.patch("aviso.cli.main._prompt", side_effect=(
                    prompts if prompts is not None else AssertionError("credentials must not be prompted"))) as prompt:
            service.return_value.start.return_value = {"verification_required": False, "account": {}}
            code, output, error = self.invoke(arguments or ["login", "--json"],
                                              environment=environment, interactive=interactive)
        self.assertEqual(code, 0, error)
        self.assertEqual(error, "")
        return service.return_value, prompt, output

    def test_bare_tty_login_uses_linux_pair_without_prompt_or_password_storage(self):
        save_credentials(self.paths, "stored@example.invalid", "stored-password")
        original = (self.paths.data / "env").read_bytes()
        service, prompt, output = self.login(environment={
            "AVISO_EMAIL": "linux@example.invalid", "AVISO_PASSWORD": "linux-password"})
        service.start.assert_called_once_with("linux@example.invalid", "linux-password", save_password=False)
        prompt.assert_not_called()
        self.assertNotIn("linux-password", output)
        self.assertEqual((self.paths.data / "env").read_bytes(), original)

    def test_bare_tty_login_uses_stored_pair_without_prompt(self):
        save_credentials(self.paths, "stored@example.invalid", "stored-password")
        service, prompt, _ = self.login()
        service.start.assert_called_once_with("stored@example.invalid", "stored-password", save_password=False)
        prompt.assert_not_called()

    def test_explicit_flags_override_complete_linux_environment(self):
        service, prompt, _ = self.login(environment={
            "AVISO_EMAIL": "linux@example.invalid", "AVISO_PASSWORD": "linux-password"},
            arguments=["login", "--email", "flag@example.invalid", "--password", "flag-password", "--json"])
        service.start.assert_called_once_with("flag@example.invalid", "flag-password", save_password=False)
        prompt.assert_not_called()

    def test_changing_email_prompts_instead_of_using_another_accounts_password(self):
        save_credentials(self.paths, "stored@example.invalid", "stored-password")
        service, prompt, _ = self.login(environment={
            "AVISO_EMAIL": "linux@example.invalid", "AVISO_PASSWORD": "linux-password"},
            arguments=["login", "--email", "other@example.invalid", "--json"], prompts=["other-password"])
        prompt.assert_called_once_with("Password: ", secret=True)
        service.start.assert_called_once_with("other@example.invalid", "other-password", save_password=False)

    def test_partial_environment_prompts_only_for_missing_password(self):
        service, prompt, _ = self.login(environment={"AVISO_EMAIL": "linux@example.invalid"},
                                         prompts=["entered-password"])
        prompt.assert_called_once_with("Password: ", secret=True)
        service.start.assert_called_once_with("linux@example.invalid", "entered-password", save_password=False)

    def test_empty_environment_prompts_for_both_fields(self):
        service, prompt, _ = self.login(environment={"AVISO_EMAIL": "", "AVISO_PASSWORD": ""},
                                         prompts=["typed@example.invalid", "typed-password"])
        self.assertEqual(prompt.call_args_list, [mock.call("Email: "), mock.call("Password: ", secret=True)])
        service.start.assert_called_once_with("typed@example.invalid", "typed-password", save_password=False)

    def test_linux_pair_works_in_noninteractive_mode(self):
        service, prompt, _ = self.login(environment={
            "AVISO_EMAIL": "linux@example.invalid", "AVISO_PASSWORD": "linux-password"}, interactive=False)
        service.start.assert_called_once_with("linux@example.invalid", "linux-password", save_password=False)
        prompt.assert_not_called()

    def test_noninteractive_incomplete_credentials_fail_before_login(self):
        with mock.patch("aviso.cli.main.Client"), mock.patch("aviso.cli.main.AuthService") as service, \
                mock.patch("aviso.cli.main._prompt", side_effect=AssertionError("must not prompt")):
            code, output, error = self.invoke(["login", "--json"], environment={"AVISO_EMAIL": "linux@example.invalid"})
        self.assertEqual(code, 2)
        self.assertNotIn("linux@example.invalid", output + error)
        service.assert_not_called()
