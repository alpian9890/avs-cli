import importlib.util
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from helpers import TemporaryUser
from aviso.cli.main import main
from aviso.telemetry import AttemptMetrics
from aviso.ui.progress import Progress


class TTY(io.StringIO):
    @property
    def encoding(self):
        return "utf-8"

    def isatty(self):
        return True


class CliProgressBuildTests(TemporaryUser):
    def invoke(self, arguments):
        output, error = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home), "TERM": "dumb"}, clear=True):
            with redirect_stdout(output), redirect_stderr(error):
                code = main(arguments)
        return code, output.getvalue(), error.getvalue()

    def test_local_commands_have_no_network_and_json_is_clean(self):
        with mock.patch("aviso.cli.main.Client", side_effect=AssertionError("local command must not create HTTP client")):
            for arguments in (["useragent", "--json"], ["usage", "--json"], ["--json", "install", "--dry-run"]):
                code, output, error = self.invoke(arguments)
                self.assertEqual(code, 0)
                json.loads(output)
                self.assertEqual(error, "")
            self.assertFalse(self.paths.data.exists())
            code, _, _ = self.invoke(["useragent", "set", "fixture/1.0", "--json"])
            self.assertEqual(code, 0)
            code, output, _ = self.invoke(["useragent", "--json"])
            self.assertEqual(json.loads(output)["user_agent"], "fixture/1.0")

    def test_missing_session_and_uninstall_confirmation_fail_closed(self):
        code, output, error = self.invoke(["status", "--json"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output)["network"]["requests"], 0)
        self.assertEqual(error, "")
        self.assertFalse(self.paths.data.exists())
        code, output, error = self.invoke(["uninstall", "--bin-dir", str(self.paths.bin_dir)])
        self.assertEqual(code, 2)
        self.assertIn("--yes", error)
        self.assertFalse(self.paths.data.exists())

    def test_unexpected_error_never_echoes_sensitive_exception_detail(self):
        with mock.patch("aviso.cli.main._run", side_effect=RuntimeError("fixture-sensitive-value")):
            code, output, error = self.invoke(["usage", "--json"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(output)["error"]["type"], "InternalError")
        self.assertNotIn("fixture-sensitive-value", output + error)

    def test_latest_useragent_refresh_is_explicit_and_persists_auto_profile(self):
        from aviso.browser import VERSION_URL
        from aviso.client import Response
        payload = {"versions": [{"version": "161.0.8240.7",
                   "name": "chrome/platforms/android/channels/stable/versions/161.0.8240.7"}]}
        with mock.patch("aviso.services.useragent.Client") as factory:
            factory.return_value.request.return_value = Response(200, json.dumps(payload).encode(), VERSION_URL)
            code, output, error = self.invoke(["useragent", "--latest", "--json"])
        self.assertEqual(code, 0)
        self.assertIn("Chrome/161.0.8240.7", json.loads(output)["user_agent"])
        self.assertEqual(error, "")
        code, output, error = self.invoke(["useragent", "--json"])
        self.assertEqual(json.loads(output)["chrome_version_source"], "cache")

    def test_latest_cannot_silently_replace_custom_set_argument(self):
        code, output, error = self.invoke(["useragent", "--latest", "set", "custom/1"])
        self.assertEqual(code, 2)
        self.assertFalse(self.paths.data.exists())

    def test_new_login_applies_latest_profile_to_both_client_and_auth_service(self):
        from aviso.browser import USER_AGENT_TEMPLATE, VERSION_URL
        from aviso.client import Response
        payload = {"versions": [{"version": "161.0.8240.7",
                   "name": "chrome/platforms/android/channels/stable/versions/161.0.8240.7"}]}
        with mock.patch("aviso.services.useragent.Client") as metadata_client, \
                mock.patch("aviso.cli.main.Client") as account_client, \
                mock.patch("aviso.cli.main.AuthService") as service:
            metadata_client.return_value.request.return_value = Response(200, json.dumps(payload).encode(), VERSION_URL)
            service.return_value.start.return_value = {"verification_required": False, "account": {}}
            code, output, _error = self.invoke(["login", "--email", "fixture@example.invalid", "--password", "fixture", "--json"])
            self.assertEqual(code, 0)
            expected = USER_AGENT_TEMPLATE.format(version="161.0.8240.7")
            self.assertEqual(account_client.return_value.settings.user_agent, expected)
            self.assertEqual(service.call_args.args[0].user_agent, expected)

    def test_custom_login_user_agent_never_fetches_or_changes_version(self):
        with mock.patch("aviso.services.useragent.Client", side_effect=AssertionError("custom UA must be preserved")), \
                mock.patch("aviso.cli.main.Client"), \
                mock.patch("aviso.cli.main.AuthService") as service:
            service.return_value.start.return_value = {"verification_required": False, "account": {}}
            code, _output, _error = self.invoke(["login", "--email", "fixture@example.invalid", "--password", "fixture", "--user-agent", "custom/1", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(service.call_args.args[0].user_agent, "custom/1")

    def test_one_transient_row_then_one_footer(self):
        output = TTY()
        with mock.patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            progress = Progress(self.settings, stream=output, color="always")
            for latency in (500, 2500, 5500):
                progress.start("GET", "/settings", 0)
                progress.finish(AttemptMetrics(8400, 600, latency, 200))
            progress.close()
            text = output.getvalue()
            self.assertNotIn("\n", text)
            self.assertIn("\033[32m", text)
            self.assertIn("\033[33m", text)
            self.assertIn("\033[31m", text)
            progress.footer({"requests": 3, "bytes_received": 25200, "bytes_sent": 1800,
                             "total_elapsed_ms": 8500})
        self.assertEqual(output.getvalue().count("\n"), 1)

    def test_json_has_no_spinner_even_with_tty(self):
        output = TTY()
        progress = Progress(self.settings, stream=output, json_mode=True)
        progress.start("GET", "/", 0)
        progress.finish(AttemptMetrics(10, 5, 10, 200))
        progress.close()
        self.assertEqual(output.getvalue(), "")

    def test_build_guard_without_invoking_a_build(self):
        file = Path(__file__).resolve().parents[1] / "scripts/build/build_linux.py"
        spec = importlib.util.spec_from_file_location("avs_ci_build_guard", file)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch("subprocess.run", side_effect=AssertionError("no build is allowed in source tests")):
            with self.assertRaisesRegex(RuntimeError, "Build binary hanya"):
                module.require_github_actions("amd64", environment={})
            environment = {"GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "fixture", "RUNNER_ARCH": "X64"}
            module.require_github_actions("amd64", environment=environment, machine="x86_64")
            with self.assertRaises(RuntimeError):
                module.require_github_actions("arm64", environment=environment, machine="x86_64")
            with self.assertRaises(RuntimeError):
                module.require_github_actions("amd64", environment={**environment, "AVISO_PASSWORD": "fixture"}, machine="x86_64")
