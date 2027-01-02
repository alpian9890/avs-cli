"""Foreground task runner with full timers and conservative mutation handling."""
from __future__ import annotations

import time
import uuid
from decimal import Decimal

from aviso.errors import AuthenticationRequired, AvsError, NetworkError, SessionExpired, UnexpectedResponse
from aviso.services.session import SessionService
from aviso.services.task_visit import TargetClient
from aviso.stores.task_journal import TERMINAL, TaskJournal
from aviso.tasks.adapter import TaskAdapter
from aviso.tasks.messages import Messages
from aviso.tasks.models import OutcomeUnknown, TaskCooldown, TaskRejected
from aviso.ui.task_progress import TaskProgress
from aviso.utils.files import read_json


class TaskRunner:
    def __init__(self, settings, client, tracker, progress, stop, *, clock=time.monotonic,
                 waiter=None, visitor=None, adapter_factory=TaskAdapter):
        self.settings, self.client, self.tracker, self.progress = settings, client, tracker, progress
        self.stop, self.clock = stop, clock
        self.waiter = waiter or stop.wait
        self.ui = TaskProgress(progress)
        self.visitor = visitor or TargetClient(settings, tracker, progress)
        self.adapter_factory = adapter_factory
        self.journal = TaskJournal(settings.paths)
        self.messages = Messages()
        self.sessions = SessionService(settings, client,
            on_relogin=lambda: self.emit("notice", message="Sesi berakhir; login ulang otomatis dengan credential yang tersedia."))
        self.debug, self.log_warned, self.session = False, False, None
        self.summary = {"started": 0, "confirmed": 0, "rejected": 0, "cancelled": 0,
                        "unknown": 0, "empty_polls": 0, "server_reported_reward_rub": "0", "stopped": False}

    def emit(self, name, **fields):
        if "message" in fields:
            fields["message"] = self.messages.text(fields["message"])
        event = {"event": name, **fields}
        self.ui.event(event)
        if self.debug:
            try:
                self.journal.event(event)
            except (OSError, AvsError):
                if not self.log_warned:
                    self.progress.warning("Log debug tidak dapat ditulis; request tidak dikirim ulang.")
                    self.log_warned = True

    def wait(self, seconds, label, *, countdown=True):
        self.tracker.flush()
        if countdown:
            self.ui.wait_start(label, seconds)
        started = self.clock()
        deadline = started + seconds
        try:
            while self.clock() < deadline:
                if self.stop.is_set():
                    return False
                now = self.clock()
                if countdown:
                    self.ui.tick(label, now - started, seconds)
                if self.waiter(min(0.2 if countdown else 0.5, max(0, deadline - now))):
                    return False
            return not self.stop.is_set()
        finally:
            self.ui.clear()

    def check_session(self):
        current = read_json(self.settings.paths.data / "account.json")
        if any(current.get(k) != self.session.get(k) for k in ("id", "cookie_sha256", "auth_user_agent")):
            raise AuthenticationRequired("Sesi atau akun berubah saat runner aktif; hentikan dan periksa tugas di AVISO.")

    def bind_session(self, jar, metadata):
        self.session = metadata
        self.client.jar, self.visitor.jar = jar, jar
        self.messages.jar = jar
        self.messages.add(metadata.get("email"), metadata.get("nickname"))

    def run(self, kind, *, retry_delay=20, max_tasks=None, discard_pending=False, debug=False):
        started = self.clock()
        self.debug = debug
        self.summary["kind"] = kind
        def checkpoint(operation):
            if self.stop.is_set():
                raise KeyboardInterrupt
            self.journal.update(operation=operation)

        def create_adapter():
            return self.adapter_factory(kind, self.client, self.visitor, self.messages,
                self.session["id"], uuid.uuid4().hex, checkpoint=checkpoint)
        queue, seen, listed_at, failures = [], set(), float("-inf"), 0
        with self.journal.lock():
            self.journal.check(discard=discard_pending)
            self.bind_session(*self.sessions.load())
            adapter = create_adapter()
            try:
                while not self.stop.is_set() and (max_tasks is None or self.summary["started"] < max_tasks):
                    self.check_session()
                    if not queue or self.clock() - listed_at >= 300:
                        try:
                            queue = [task for task in adapter.read() if task.id not in seen]
                            self.sessions.verified()
                            listed_at, failures = self.clock(), 0
                        except SessionExpired:
                            self.bind_session(*self.sessions.renew(expected_account_id=self.session["id"]))
                            adapter = create_adapter()
                            queue, listed_at = [], float("-inf")
                            continue
                        except TaskCooldown as exc:
                            seconds = max(retry_delay, exc.seconds)
                            self.emit("cooldown", message=str(exc), seconds=seconds)
                            if not self.wait(seconds, "Cooldown", countdown=False):
                                break
                            continue
                        except NetworkError:
                            failures += 1
                            if failures >= 3:
                                raise
                            seconds = min(60, retry_delay * failures)
                            self.emit("retry", message="Pembacaan daftar gagal sementara.", seconds=seconds)
                            if not self.wait(seconds, "Retry", countdown=False):
                                break
                            continue
                    if self.stop.is_set():
                        break
                    if not queue:
                        self.summary["empty_polls"] += 1
                        self.emit("empty", message="Belum ada tugas baru yang sesuai.", seconds=retry_delay)
                        if not self.wait(retry_delay, "Menunggu tugas"):
                            break
                        continue
                    candidate = queue.pop(0)
                    seen.add(candidate.id)
                    self.summary["started"] += 1
                    self.messages.add(candidate.hash or None)
                    self.emit("candidate", task_id=candidate.id, kind=kind, duration=candidate.duration)
                    self.journal.begin(candidate, self.session["id"], self.session["cookie_sha256"], self.settings.user_agent)
                    try:
                        active = adapter.start(candidate)
                    except TaskRejected as exc:
                        self.journal.update(state="rejected", message=self.messages.text(str(exc)))
                        self.summary["rejected"] += 1
                        self.emit("server", message=str(exc))
                        self.emit("result", outcome="rejected")
                        continue
                    self.journal.update(state="started", lease=active.private_record())
                    self.messages.add(active.hash or None, active.report_id or None)
                    if self.stop.is_set():
                        break
                    wait_duration = max(candidate.duration, active.duration)
                    self.emit("task", task_id=candidate.id, kind=kind, duration=wait_duration)
                    if active.duration != candidate.duration:
                        self.emit("notice", message=f"Timer start berbeda; durasi penuh yang digunakan {wait_duration}s.")
                    self.journal.update(state="visiting")
                    try:
                        result = self.visitor.touch(active.target)
                        if not result.ok:
                            raise UnexpectedResponse(f"Target menolak kunjungan (HTTP {result.statuses[-1]}).")
                    except (NetworkError, UnexpectedResponse) as exc:
                        self.emit("error", message=str(exc))
                        cancellation = adapter.cancel_after_failed_visit(active)
                        if cancellation is None:
                            raise OutcomeUnknown("Kunjungan gagal; task belum dapat dilepas otomatis. Periksa tugas pada AVISO.")
                        self.journal.update(state="cancelled", message=cancellation)
                        self.summary["cancelled"] += 1
                        self.emit("server", message=cancellation)
                        continue
                    self.journal.update(state="waiting")
                    if active.initial_delay_ms and not self.wait(active.initial_delay_ms / 1000, "Persiapan"):
                        break
                    timer_start = self.clock()
                    if not self.wait(wait_duration, "Durasi tugas"):
                        break
                    timer_elapsed = self.clock() - timer_start
                    guard_start = self.clock()
                    if not self.wait(1, "Jeda konfirmasi"):
                        break
                    guard_elapsed = self.clock() - guard_start
                    self.check_session()
                    self.journal.update(state="submitting", timer_elapsed_seconds=timer_elapsed,
                                        guard_elapsed_seconds=guard_elapsed, duration_waited_seconds=wait_duration)
                    outcome = adapter.confirm(active)
                    self.journal.update(state="confirmed" if outcome.accepted else "rejected",
                                        message=outcome.message, server_reward=outcome.reward)
                    key = "confirmed" if outcome.accepted else "rejected"
                    self.summary[key] += 1
                    if outcome.accepted and outcome.reward is not None:
                        self.summary["server_reported_reward_rub"] = str(Decimal(self.summary["server_reported_reward_rub"]) + Decimal(outcome.reward))
                    self.emit("server", message=outcome.message)
                    self.emit("result", outcome=key, reward=outcome.reward)
                if self.stop.is_set():
                    self.summary["stopped"] = True
                    if self.journal.record and self.journal.record["state"] not in TERMINAL:
                        self.journal.update(state="interrupted")
                        self.emit("unknown", message="Runner dihentikan; task aktif disimpan untuk pemeriksaan, tanpa confirm otomatis.")
            except BaseException:
                if self.journal.record and self.journal.record["state"] not in TERMINAL:
                    self.journal.update(state="outcome_unknown")
                    self.summary["unknown"] += 1
                    self.emit("unknown", message="Hasil task belum dapat dipastikan; journal disimpan dan request tidak diulang.")
                raise
            finally:
                self.summary["elapsed_seconds"] = round(self.clock() - started, 3)
                self.tracker.flush()
                self.ui.clear()
        return self.summary
