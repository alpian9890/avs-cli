"""One runner lease and an atomic record of potentially accepted operations."""
from __future__ import annotations

import fcntl
import json
import os
import stat
from contextlib import contextmanager
from datetime import datetime, timezone

from aviso.errors import AvsError, ConfigError
from aviso.utils.files import check_regular, private_dir, read_json, write_json

TERMINAL = {"confirmed", "rejected", "cancelled"}


class TaskJournal:
    def __init__(self, paths):
        self.directory = paths.data / "tasks"
        self.path = self.directory / "active.json"
        self.record = None

    @contextmanager
    def lock(self):
        private_dir(self.directory)
        fd = os.open(self.directory / "runner.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                raise AvsError("File lock runner tidak aman.")
            os.fchmod(fd, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ConfigError("Runner AVS lain masih aktif untuk direktori akun ini.") from exc
            yield
        finally:
            os.close(fd)

    def check(self, *, discard=False):
        try:
            old = read_json(self.path)
        except FileNotFoundError:
            return
        if old.get("schema_version") != 1 or old.get("state") not in TERMINAL | {
                "starting", "started", "visiting", "waiting", "submitting", "interrupted", "outcome_unknown"}:
            raise AvsError("Journal tugas tidak valid; file asli dipertahankan.")
        if old["state"] not in TERMINAL:
            if not discard:
                raise AvsError("Ada tugas yang belum dapat dipastikan. Periksa tugas pada AVISO; setelah yakin, "
                               "gunakan --discard-pending untuk melepas catatan lokal tanpa mengirim ulang request.")
            write_json(self.directory / "discarded.json", old)
            self.path.unlink()

    def begin(self, candidate, account_id, cookie_digest, user_agent):
        self.record = {"schema_version": 1, "state": "starting", "kind": candidate.kind,
                       "task_id": candidate.id, "account_id": account_id,
                       "session_digest": cookie_digest, "user_agent": user_agent,
                       "duration": candidate.duration}
        self.update()

    def update(self, **values):
        if self.record is None:
            return
        self.record.update(values, updated_at=datetime.now(timezone.utc).isoformat())
        write_json(self.path, self.record)

    def event(self, value):
        path = self.directory / "events.jsonl"
        if path.exists() or path.is_symlink():
            info = check_regular(path)
            if info.st_size > 1_048_576:
                previous = self.directory / "events.previous.jsonl"
                if previous.is_symlink():
                    raise AvsError("Tujuan log tidak aman.")
                os.replace(path, previous)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(json.dumps(value, ensure_ascii=False) + "\n")
