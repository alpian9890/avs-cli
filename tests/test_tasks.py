import io
import json
import os
import stat
import threading
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from unittest import mock
from urllib.parse import urlsplit

from helpers import LOGIN, TemporaryUser, cookie_jar
from task_fixtures import EMPTY_SURF, EMPTY_YOUTUBE, ProtocolClient, SURF_LIST, YOUTUBE_LIST, duration_notice, start_body
from aviso.cli.main import main
from aviso.errors import AuthenticationRequired, AvsError, ConfigError, NetworkError, UnexpectedResponse
from aviso.parsers.tasks import candidates, lease, reward_amount
from aviso.services.task_runner import TaskRunner
from aviso.services.task_visit import VisitResult
from aviso.stores.session import SessionStore
from aviso.stores.task_journal import TaskJournal
from aviso.stores.usage import UsageStore
from aviso.tasks.adapter import TaskAdapter
from aviso.tasks.messages import Messages
from aviso.tasks.models import Candidate, TaskCooldown
from aviso.telemetry import UsageTracker
from aviso.ui.progress import Progress
from aviso.utils.files import read_json, write_json


class Clock:
    def __init__(self):
        self.value, self.hook = 0.0, None

    def __call__(self):
        return self.value

    def wait(self, seconds):
        self.value += seconds
        return self.hook(self.value) if self.hook else False


class Visitor:
    jar = None

    def __init__(self):
        self.calls = []
        self.fail_target = False

    def touch(self, url, *, resource=False):
        self.calls.append((url, resource))
        ok = resource or not self.fail_target
        return VisitResult(ok, (200 if ok else 403,), ("text/javascript" if resource else "text/html",))


class TaskTests(TemporaryUser):
    def setup_runner(self, kind):
        SessionStore(self.paths).save(cookie_jar(), {"id": 1234567, "nickname": "fixture_user",
                                                  "auth_user_agent": self.settings.user_agent})
        clock, stop, visitor = Clock(), threading.Event(), Visitor()
        client = ProtocolClient(kind, clock)
        tracker = UsageTracker(UsageStore(self.paths), "start")
        progress = Progress(self.settings, stream=io.StringIO(), json_mode=True)
        runner = TaskRunner(self.settings, client, tracker, progress, stop, clock=clock,
                            waiter=clock.wait, visitor=visitor)
        return runner, client, visitor, clock, stop

    def test_only_views_are_selected_and_template_does_not_replace_timer(self):
        tasks = candidates(YOUTUBE_LIST, "youtube_views")
        self.assertEqual([(t.id, t.duration) for t in tasks], [("41", 1)])
        active = lease(start_body("youtube_views", "tab"), tasks[0], "tab")
        self.assertEqual(active.duration, 1)
        self.assertEqual(candidates(SURF_LIST, "surfing")[0].duration, 10)

    def test_empty_lists_are_distinguished_from_unknown_markup(self):
        self.assertEqual(candidates(EMPTY_YOUTUBE, "youtube_views"), [])
        self.assertEqual(candidates(EMPTY_SURF, "surfing"), [])
        for kind in ("youtube_views", "surfing"):
            with self.assertRaises(UnexpectedResponse):
                candidates('<html>unexpected maintenance</html>', kind)

    def test_lease_binds_identity_tab_and_rejects_nonliteral_or_missing_data(self):
        task = Candidate("41", "youtube_views", 1)
        for text in (start_body("youtube_views", "other-tab"),
                     start_body("youtube_views", "tab").replace('"taskId": 41', '"taskId": 42'),
                     start_body("youtube_views", "tab").replace('"timer": 1', '"timer": eval("1")'),
                     start_body("youtube_views", "tab").replace('"hash": "fixture-confirm-hash"', '"hash": ""')):
            with self.assertRaises(UnexpectedResponse):
                lease(text, task, "tab")

    def test_youtube_complete_protocol_full_timer_guard_and_reward(self):
        runner, client, visitor, clock, stop = self.setup_runner("youtube_views")
        result = runner.run("youtube_views", max_tasks=1)
        self.assertEqual(result["confirmed"], 1)
        self.assertEqual(Decimal(result["server_reported_reward_rub"]), Decimal("0.022"))
        self.assertEqual(len(client.confirm_times), 1)
        self.assertGreaterEqual(client.confirm_times[0], 5 - 1e-9)
        self.assertEqual([resource for _, resource in visitor.calls], [True, False])
        self.assertTrue(any(c.name == "show_instruction_view" for c in client.jar))
        writes = [(path, kw) for path, kw in client.calls if path not in ("/tasks-youtube", "/tasks-surf")]
        self.assertTrue(all(kw["replay_safe"] is False and kw["follow_redirects"] is False for _, kw in writes))
        self.assertEqual(writes[-1][1]["data"]["timer"], 1)
        saved = read_json(runner.journal.path)
        self.assertEqual(saved["state"], "confirmed")
        self.assertGreaterEqual(saved["timer_elapsed_seconds"], 1 - 1e-9)
        self.assertGreaterEqual(saved["guard_elapsed_seconds"], 1 - 1e-9)
        self.assertEqual(stat.S_IMODE(runner.journal.path.stat().st_mode), 0o600)

    def test_surfing_full_duration_and_server_confirmation(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        result = runner.run("surfing", max_tasks=1)
        self.assertEqual(result["confirmed"], 1)
        self.assertGreaterEqual(client.confirm_times[0], 14 - 1e-9)
        self.assertEqual(result["server_reported_reward_rub"], "0.017")
        self.assertEqual(client.calls[-1][1]["data"]["func"], "confirm-serf")

    def test_youtube_240_second_task_follows_duration_notice_then_full_timer(self):
        runner, client, visitor, clock, stop = self.setup_runner("youtube_views")
        client.listings = [YOUTUBE_LIST.replace('id="ads_timer_41" value="1"', 'id="ads_timer_41" value="240"')]
        client.start_duration, client.duration_notice = 240, True
        result = runner.run("youtube_views", max_tasks=1)
        self.assertEqual(result["confirmed"], 1)
        self.assertGreaterEqual(client.confirm_times[0], 244 - 1e-9)
        self.assertEqual(sum("btn_confirm_redirect=1" in path for path, _ in client.calls), 1)
        self.assertEqual([resource for _, resource in visitor.calls], [True, False])
        self.assertEqual(client.calls[-1][1]["data"]["timer"], 240)
        self.assertGreaterEqual(read_json(runner.journal.path)["timer_elapsed_seconds"], 240 - 1e-9)

    def test_task_display_waits_for_validated_start_metadata(self):
        runner, client, *_ = self.setup_runner("youtube_views")
        displayed_states = []
        original = runner.ui.event
        def observe(event):
            if event["event"] == "task":
                displayed_states.append(read_json(runner.journal.path)["state"])
            original(event)
        runner.ui.event = observe
        runner.run("youtube_views", max_tasks=1)
        self.assertEqual(displayed_states, ["started"])

    def test_duration_notice_links_are_bound_to_task_tab_origin_and_action(self):
        from aviso.client import Response
        for following in (
                'https://outside.invalid/go/create-task-view.php?id=41&amp;tabId={tab}&amp;btn_confirm_redirect=1',
                '/go/create-task-view.php?id=42&amp;tabId={tab}&amp;btn_confirm_redirect=1',
                '/go/create-task-view.php?id=41&amp;tabId=other&amp;btn_confirm_redirect=1',
                '/go/create-task-view.php?id=41&amp;tabId={tab}&amp;btn_confirm_redirect=0'):
            with self.subTest(following=following):
                runner, client, *_ = self.setup_runner("youtube_views")
                request = client.request
                def changed_notice(path, **kwargs):
                    if urlsplit(path).path.startswith('/go/') and any(c.name == "show_instruction_view" for c in client.jar):
                        return Response(200, duration_notice(client.tab, following=following.format(tab=client.tab)).encode(), client.origin + path)
                    return request(path, **kwargs)
                client.request = changed_notice
                with self.assertRaises(UnexpectedResponse):
                    runner.run("youtube_views", max_tasks=1, discard_pending=True)
                self.assertFalse(client.confirm_times)
                self.assertFalse(any("btn_confirm_redirect" in path for path, _ in client.calls))

    def test_repeated_duration_notice_is_not_followed_in_a_loop(self):
        from aviso.client import Response
        runner, client, *_ = self.setup_runner("youtube_views")
        request = client.request
        def repeated_notice(path, **kwargs):
            result = request(path, **kwargs)
            if urlsplit(path).path.startswith('/go/') and any(c.name == "show_instruction_view" for c in client.jar):
                result = Response(200, duration_notice(client.tab).encode(), client.origin + path)
            return result
        client.request = repeated_notice
        with self.assertRaises(UnexpectedResponse):
            runner.run("youtube_views", max_tasks=1)
        self.assertEqual(sum("btn_confirm_redirect=1" in path for path, _ in client.calls), 1)
        self.assertFalse(client.confirm_times)

    def test_never_shortens_page_timer_when_start_duration_differs(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        client.start_duration = 1
        result = runner.run("surfing", max_tasks=1)
        self.assertEqual(result["confirmed"], 1)
        self.assertGreaterEqual(client.confirm_times[0], 14 - 1e-9)
        self.assertEqual(read_json(runner.journal.path)["duration_waited_seconds"], 10)

    def test_more_than_three_empty_polls_continue_at_twenty_seconds(self):
        runner, client, visitor, clock, stop = self.setup_runner("youtube_views")
        client.listings = [EMPTY_YOUTUBE] * 5 + [YOUTUBE_LIST]
        result = runner.run("youtube_views", max_tasks=1)
        self.assertEqual(result["empty_polls"], 5)
        self.assertEqual(result["confirmed"], 1)
        self.assertGreaterEqual(client.confirm_times[0], 105 - 1e-9)

    def test_interrupt_during_timer_never_confirms_or_restarts_pending(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        def interrupt(value):
            if value >= 4:
                stop.set()
            return stop.is_set()
        clock.hook = interrupt
        result = runner.run("surfing", max_tasks=1)
        self.assertTrue(result["stopped"])
        self.assertFalse(client.confirm_times)
        self.assertEqual(read_json(runner.journal.path)["state"], "interrupted")
        again, client2, *_ = self.setup_runner("surfing")
        with self.assertRaisesRegex(AvsError, "belum dapat dipastikan"):
            again.run("surfing", max_tasks=1)
        self.assertEqual(client2.calls, [])

    def test_confirmation_timeout_is_once_and_persists_unknown(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        client.confirm_error = NetworkError("fixture ambiguous outcome")
        with self.assertRaises(NetworkError):
            runner.run("surfing", max_tasks=1)
        self.assertEqual(len(client.confirm_times), 1)
        self.assertEqual(read_json(runner.journal.path)["state"], "outcome_unknown")

    def test_failed_surfing_visit_cancels_without_claiming_completion(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        visitor.fail_target = True
        result = runner.run("surfing", max_tasks=1)
        self.assertEqual(result["cancelled"], 1)
        self.assertEqual(result["confirmed"], 0)
        self.assertEqual(client.calls[-1][1]["data"]["func"], "refuse-serf")
        self.assertFalse(any(kw.get("data", {}).get("func") == "confirm-serf" for _, kw in client.calls))

    def test_second_runner_lock_and_explicit_local_discard(self):
        journal = TaskJournal(self.paths)
        with journal.lock():
            with self.assertRaises(ConfigError):
                with TaskJournal(self.paths).lock():
                    self.fail("second lock acquired")
            journal.begin(Candidate("51", "surfing", 10), 1234567, "fixture-digest", "fixture-agent")
        with journal.lock():
            journal.check(discard=True)
        self.assertFalse(journal.path.exists())
        self.assertEqual(read_json(journal.directory / "discarded.json")["task_id"], "51")

    def test_server_messages_keep_wording_and_redact_secrets_and_ansi(self):
        messages = Messages(cookie_jar("fixture-secret-cookie"))
        messages.add("fixture-sensitive-email@example.invalid", "fixture-sensitive-hash")
        text = messages.text('<b>Ошибка сервера</b> fixture-sensitive-hash fixture-secret-cookie '
                             '\x1b[2J fixture-sensitive-email@example.invalid <script>private-code</script>')
        self.assertIn("Ошибка сервера", text)
        for value in ("fixture-sensitive-hash", "fixture-secret-cookie", "fixture-sensitive-email", "private-code", "\x1b"):
            self.assertNotIn(value, text)

    def test_ui_preference_does_not_mask_reward_digits(self):
        import http.cookiejar
        jar = cookie_jar()
        jar.set_cookie(http.cookiejar.Cookie(0, "show_instruction_view", "1", None, False,
            "aviso.bz", False, False, "/", True, True, None, True, None, None, {}, False))
        message = "На ваш счет начислено <b>0.194</b> руб."
        self.assertEqual(Messages(jar).text(message), "На ваш счет начислено 0.194 руб.")

    def test_reward_parsing_is_independent_of_secret_masking_and_excludes_scripts(self):
        runner, client, *_ = self.setup_runner("youtube_views")
        runner.messages.add("0.022")
        result = runner.run("youtube_views", max_tasks=1)
        self.assertEqual(result["server_reported_reward_rub"], "0.022")
        self.assertIn("[redacted]", read_json(runner.journal.path)["message"])
        self.assertIsNone(reward_amount('<script>На ваш счет начислено 999 руб.</script>'))
        self.assertIsNone(reward_amount('На ваш счет начислено -10 руб.'))

    def test_session_change_during_wait_stops_before_confirmation(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        changed = []
        def change_account(value):
            if value >= 4 and not changed:
                data = read_json(self.paths.data / "account.json")
                data["id"] = 7654321
                write_json(self.paths.data / "account.json", data)
                changed.append(True)
            return False
        clock.hook = change_account
        with self.assertRaises(AuthenticationRequired):
            runner.run("surfing", max_tasks=1)
        self.assertFalse(client.confirm_times)
        self.assertEqual(read_json(runner.journal.path)["state"], "outcome_unknown")

    def test_expired_listing_relogs_before_start_and_refreshes_session_binding(self):
        runner, client, visitor, clock, stop = self.setup_runner("youtube_views")
        client.listings = [EMPTY_YOUTUBE, LOGIN,
                           YOUTUBE_LIST.replace("fixture-session-binding", "fixture-renewed-binding")]
        def renew(_email, _password, **kwargs):
            SessionStore(self.paths).save(cookie_jar("fixture-renewed-session"), {
                "id": 1234567, "auth_user_agent": self.settings.user_agent})
            return {"verification_required": False}
        with mock.patch.dict(os.environ, {"AVISO_EMAIL": "fixture@example.invalid",
                                         "AVISO_PASSWORD": "fixture-password"}, clear=True), \
                mock.patch("aviso.services.session.AuthService") as service:
            service.return_value.start.side_effect = renew
            result = runner.run("youtube_views", max_tasks=1)
        self.assertEqual(result["confirmed"], 1)
        self.assertEqual(result["empty_polls"], 1)
        service.return_value.start.assert_called_once_with("fixture@example.invalid", "fixture-password",
            persist_credentials=False, expected_account_id=1234567)
        self.assertEqual(client.calls[-1][1]["data"]["sid"], "fixture-renewed-binding")
        self.assertGreaterEqual(client.confirm_times[0], 25 - 1e-9)

    def test_pending_journal_blocks_automatic_login_before_any_request(self):
        runner, client, *_ = self.setup_runner("youtube_views")
        journal = TaskJournal(self.paths)
        with journal.lock():
            journal.begin(Candidate("41", "youtube_views", 240), 1234567, "fixture-digest", "fixture-agent")
            journal.update(state="outcome_unknown")
        (self.paths.data / "cookies.txt").unlink()
        with mock.patch.dict(os.environ, {"AVISO_EMAIL": "fixture@example.invalid",
                                         "AVISO_PASSWORD": "fixture-password"}, clear=True), \
                mock.patch("aviso.services.session.AuthService") as service:
            with self.assertRaisesRegex(AvsError, "belum dapat dipastikan"):
                runner.run("youtube_views", max_tasks=1)
        service.assert_not_called()
        self.assertEqual(client.calls, [])

    def test_expiry_during_confirmation_does_not_relogin_or_replay_confirm(self):
        from aviso.client import Response
        runner, client, *_ = self.setup_runner("youtube_views")
        request = client.request
        def expired_confirm(path, **kwargs):
            result = request(path, **kwargs)
            if path.endswith("ajax-youtube-external.php"):
                return Response(200, LOGIN.encode(), client.origin + path)
            return result
        client.request = expired_confirm
        with mock.patch("aviso.services.session.AuthService") as service:
            with self.assertRaises(AuthenticationRequired):
                runner.run("youtube_views", max_tasks=1)
        service.assert_not_called()
        self.assertEqual(len(client.confirm_times), 1)
        self.assertEqual(read_json(runner.journal.path)["state"], "outcome_unknown")

    def test_stop_while_reading_does_not_start_returned_candidate(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        request = client.request
        def stop_after_read(path, **kwargs):
            result = request(path, **kwargs)
            stop.set()
            return result
        client.request = stop_after_read
        result = runner.run("surfing", max_tasks=1)
        self.assertEqual(result["started"], 0)
        self.assertTrue(result["stopped"])
        self.assertEqual(len(client.calls), 1)

    def test_completed_candidate_is_not_restarted_when_listing_is_cached(self):
        runner, client, visitor, clock, stop = self.setup_runner("youtube_views")
        def halt(value):
            if value >= 25:
                stop.set()
            return stop.is_set()
        clock.hook = halt
        result = runner.run("youtube_views", max_tasks=2)
        self.assertEqual(result["started"], 1)
        self.assertEqual(result["confirmed"], 1)
        self.assertGreaterEqual(result["empty_polls"], 1)

    def test_debug_log_is_private_and_does_not_contain_session_values(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        runner.run("surfing", max_tasks=1, debug=True)
        path = runner.journal.directory / "events.jsonl"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertTrue(any(row["event"] == "server" for row in rows))
        for secret in ("fixture-surf-token", "fixture-surf-binding", "test-session-not-a-real-credential"):
            self.assertNotIn(secret, path.read_text())

    def test_unknown_confirmation_schema_never_claims_success(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        request = client.request
        def malformed(path, **kwargs):
            result = request(path, **kwargs)
            if (kwargs.get("data") or {}).get("func") == "confirm-serf":
                result.body = b'{"success":"false","message":"fixture"}'
            return result
        client.request = malformed
        with self.assertRaises(UnexpectedResponse):
            runner.run("surfing", max_tasks=1)
        self.assertEqual(runner.summary["confirmed"], 0)
        self.assertEqual(read_json(runner.journal.path)["state"], "outcome_unknown")

    def test_server_cooldown_is_respected_without_starting_early(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        request = client.request
        attempts = []
        def cooldown(path, **kwargs):
            if path == "/tasks-surf" and not attempts:
                attempts.append(True)
                from aviso.client import Response
                return Response(429, b'{"message":"fixture cooldown"}', client.origin + path,
                                {"Retry-After": "35"})
            return request(path, **kwargs)
        client.request = cooldown
        result = runner.run("surfing", max_tasks=1)
        self.assertEqual(result["confirmed"], 1)
        self.assertGreaterEqual(client.confirm_times[0], 49 - 1e-9)

    def test_encoded_secret_and_encoded_script_are_not_printed(self):
        messages = Messages()
        messages.add("secret@example.invalid")
        for value in ("secret&#64;example.invalid", "secret%40example.invalid",
                      "&lt;script&gt;secret@example.invalid&lt;/script&gt;"):
            result = messages.text(value)
            self.assertNotIn("secret", result)
            self.assertNotIn("%40", result)

    def test_server_rejection_message_is_kept_without_reporting_reward(self):
        runner, client, visitor, clock, stop = self.setup_runner("surfing")
        request = client.request
        def rejected(path, **kwargs):
            result = request(path, **kwargs)
            if (kwargs.get("data") or {}).get("func") == "confirm-serf":
                result.body = json.dumps({"success": False, "message": "Слишком рано"}).encode()
            return result
        client.request = rejected
        result = runner.run("surfing", max_tasks=1)
        self.assertEqual(result["confirmed"], 0)
        self.assertEqual(result["rejected"], 1)
        self.assertEqual(result["server_reported_reward_rub"], "0")
        self.assertEqual(read_json(runner.journal.path)["message"], "Слишком рано")

    def test_start_cli_requires_one_type_and_valid_options(self):
        for argv in (["start"], ["start", "--surfing", "--youtube-views"],
                     ["start", "--surfing", "--retry-delay", "0"], ["start", "--surfing", "--max-tasks", "-1"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                main(argv)
            self.assertEqual(exc.exception.code, 2)

    def test_start_without_session_has_no_network(self):
        output, error = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": str(self.home)}, clear=True), \
                mock.patch("socket.getaddrinfo", side_effect=AssertionError("must not connect")), \
                redirect_stdout(output), redirect_stderr(error):
            code = main(["start", "--surfing", "--max-tasks", "1", "--json"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(output.getvalue())["network"]["requests"], 0)
