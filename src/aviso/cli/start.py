"""Command lifecycle and interruptible foreground runner."""
from __future__ import annotations

import signal
import threading

from aviso.services.task_runner import TaskRunner


def run_start(args, settings, client, tracker, progress):
    stop = threading.Event()
    previous = {}

    def request_stop(_signal, _frame):
        stop.set()

    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            previous[number] = signal.signal(number, request_stop)
        runner = TaskRunner(settings, client, tracker, progress, stop)
        return runner.run("surfing" if args.surfing else "youtube_views",
            retry_delay=args.retry_delay if args.retry_delay is not None else settings.values["tasks"]["retry_empty_seconds"],
            max_tasks=args.max_tasks, discard_pending=args.discard_pending, debug=args.debug)
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
