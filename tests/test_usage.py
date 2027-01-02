import multiprocessing
from datetime import datetime, timedelta, timezone
from unittest import mock

from helpers import TemporaryUser
from aviso.errors import AvsError
from aviso.paths import detect_paths
from aviso.stores.usage import UsageStore
from aviso.telemetry import AttemptMetrics, UsageTracker
from aviso.utils.files import atomic_write


def parallel_write(directory, index):
    from pathlib import Path
    paths = detect_paths(home=Path(directory), bin_dir=Path(directory) / "bin", env={})
    tracker = UsageTracker(UsageStore(paths), "status")
    for _ in range(4):
        tracker.record(AttemptMetrics(100, 20, 25, 200))
    tracker.flush()


class UsageTests(TemporaryUser):
    def test_read_only_empty_report_and_idempotent_flush(self):
        store = UsageStore(self.paths)
        self.assertEqual(store.report()["totals"]["requests"], 0)
        self.assertFalse(self.paths.data.exists())
        tracker = UsageTracker(store, "status")
        tracker.record(AttemptMetrics(100, 20, 50, 200))
        tracker.flush()
        tracker.flush()
        totals = store.report()["totals"]
        self.assertEqual(totals["requests"], 1)
        self.assertEqual(totals["total_bytes"], 120)

    def test_midnight_bucket_uses_event_time_not_flush_time(self):
        store = UsageStore(self.paths)
        instant = datetime.now(timezone.utc).replace(hour=16, minute=59, second=59, microsecond=0)
        tracker = UsageTracker(store, "login")
        tracker.record(AttemptMetrics(10, 5, 10, 200, completed_at=instant))
        tracker.record(AttemptMetrics(20, 5, 10, 200, completed_at=instant + timedelta(seconds=2)))
        first = instant.astimezone(store.zone).date()
        with mock.patch.object(store, "today", return_value=first + timedelta(days=1)):
            tracker.flush()
        self.assertEqual(store.read_day(first)["bytes_received"], 10)
        self.assertEqual(store.read_day(first + timedelta(days=1))["bytes_received"], 20)

    def test_committed_batch_retry_cannot_double_count(self):
        store = UsageStore(self.paths)
        event = (1, datetime.now(timezone.utc), AttemptMetrics(99, 1, 10, 200).counters())
        store.commit("fixture-writer", "status", [event])
        store.commit("fixture-writer", "status", [event])
        self.assertEqual(store.report()["totals"]["requests"], 1)

    def test_failed_write_keeps_pending_and_warns_once(self):
        store, warning = UsageStore(self.paths), mock.Mock()
        tracker = UsageTracker(store, "status", warning)
        tracker.record(AttemptMetrics(10, 2, 10, 200))
        with mock.patch.object(store, "commit", side_effect=OSError("disk full")):
            tracker.flush()
            tracker.flush()
        self.assertEqual(len(tracker.pending), 1)
        self.assertEqual(warning.call_count, 1)
        tracker.flush()
        self.assertTrue(tracker.summary()["persisted"])

    def test_corrupt_record_is_preserved_instead_of_reset(self):
        store = UsageStore(self.paths)
        path = store.directory / (store.today().isoformat() + ".json")
        atomic_write(path, b"not json")
        with self.assertRaises(AvsError):
            store.report()
        with self.assertRaises(AvsError):
            store.commit("fixture", "status", [(1, datetime.now(timezone.utc), AttemptMetrics(1, 1, 1, 200).counters())])
        self.assertEqual(path.read_bytes(), b"not json")

    def test_concurrent_processes_preserve_all_counts(self):
        processes = [multiprocessing.get_context("fork").Process(target=parallel_write, args=(str(self.home), i)) for i in range(3)]
        for process in processes:
            process.start()
        for process in processes:
            process.join(timeout=10)
            self.assertEqual(process.exitcode, 0)
        self.assertEqual(UsageStore(self.paths).report()["totals"]["requests"], 12)
