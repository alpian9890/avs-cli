"""Task events and countdown sharing the request spinner's transient row."""
from __future__ import annotations


def clock_text(seconds):
    value = max(0, int(seconds))
    hours, remainder = divmod(value, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


class TaskProgress:
    def __init__(self, progress):
        self.progress = progress

    def event(self, event):
        progress = self.progress
        if progress.json_mode or (progress.quiet and event["event"] not in ("error", "unknown")):
            return
        progress.clear()
        name = event["event"]
        if name == "task":
            text = f"Task: {event['task_id']} | Type: {event['kind']} | Duration: {event['duration']}s"
        elif name == "server":
            text = f"Server: {event['message']}"
        elif name == "result":
            text = f"Task result: {event['outcome']}"
            if event.get("reward") is not None:
                text += f" | reward {event['reward']} руб. (server)"
        elif name in ("empty", "cooldown", "retry"):
            text = f"{event['message']} Retry dalam {event['seconds']:g}s."
        else:
            text = event.get("message", "")
        if text:
            if name == "empty" and progress.enabled:
                with progress.lock:
                    progress.active = False
                    progress._draw(text, 0)
                return
            print(text, file=progress.stream, flush=True)

    def wait_start(self, label, seconds):
        self.progress.clear()
        if not self.progress.enabled and not (self.progress.json_mode or self.progress.quiet):
            print(f"{label}: {seconds:g}s", file=self.progress.stream, flush=True)

    def tick(self, label, elapsed, duration):
        progress = self.progress
        if not progress.enabled:
            return
        ratio = min(1.0, max(0.0, elapsed / duration)) if duration else 1.0
        done = int(ratio * 24)
        solid, empty = ("█", "░") if progress.unicode else ("#", "-")
        text = (f"{label} [{solid * done}{empty * (24 - done)}] {ratio * 100:3.0f}% "
                f"{clock_text(elapsed)} / {clock_text(duration)} | remaining {clock_text(duration - elapsed + 0.999)}")
        with progress.lock:
            progress.active = False
            progress._draw(text, 0)

    def clear(self):
        self.progress.clear()
