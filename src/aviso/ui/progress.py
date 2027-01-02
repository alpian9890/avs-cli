"""One transient terminal row and one final network footer."""

from __future__ import annotations

import os
import shutil
import sys
import threading
import time

FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


def format_bytes(amount: int) -> str:
    value = float(amount)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{int(value)} B" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024
    raise AssertionError


class Progress:
    def __init__(self, settings, *, quiet: bool = False, json_mode: bool = False,
                 no_spinner: bool = False, color: str | None = None, stream=None):
        self.stream = sys.stderr if stream is None else stream
        self.quiet, self.json_mode = quiet, json_mode
        self.ui = settings.ui
        self.tty = bool(self.stream.isatty()) and os.environ.get("TERM") != "dumb"
        self.enabled = self.tty and self.ui["spinner"] and not (quiet or json_mode or no_spinner)
        selected_color = color or self.ui["color"]
        self.color = (selected_color == "always" or (selected_color == "auto" and self.tty))
        self.color = self.color and "NO_COLOR" not in os.environ and not json_mode
        self.unicode = "utf" in (getattr(self.stream, "encoding", "") or "").lower()
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.active = False
        self.label, self.connection = "", ""
        self.started, self.attempt = 0.0, 0
        self.row_visible = False

    def _draw(self, text: str, elapsed: float, *, failed: bool = False) -> None:
        width = max(1, shutil.get_terminal_size((80, 24)).columns - 1)
        text = text[:width]
        code = 31 if failed or self.attempt > 0 or elapsed >= self.ui["medium_max_seconds"] else (
            33 if elapsed >= self.ui["good_max_seconds"] else 32)
        rendered = f"\033[{code}m{text}\033[0m" if self.color else text
        self.stream.write("\r\033[2K" + rendered)
        self.stream.flush()
        self.row_visible = True

    def _animate(self) -> None:
        index = 0
        while not self.stop.wait(self.ui["spinner_interval_ms"] / 1000):
            with self.lock:
                if self.active:
                    elapsed = time.monotonic() - self.started
                    frame = FRAMES[index % len(FRAMES)] if self.unicode else "|/-\\"[index % 4]
                    retry = f" | retry {self.attempt}" if self.attempt else ""
                    self._draw(f"{frame} {self.label} ... {elapsed:.1f}s{retry}{self.connection}", elapsed)
                    index += 1

    def start(self, method: str, path: str, attempt: int) -> None:
        if not self.enabled:
            return
        with self.lock:
            self.label, self.attempt = f"{method} {path[:40]}", attempt
            self.started, self.active, self.connection = time.monotonic(), True, ""
            if self.thread is None:
                self.thread = threading.Thread(target=self._animate, daemon=True, name="avs-spinner")
                self.thread.start()
            self._draw(f"{'⠋' if self.unicode else '|'} {self.label} ... 0.0s", 0)

    def connected(self, family: str, reused: bool) -> None:
        with self.lock:
            self.connection = f" | {family} | {'reused' if reused else 'new'}"

    def finish(self, event) -> None:
        if not self.enabled:
            return
        with self.lock:
            self.active = False
            elapsed = event.elapsed_ms / 1000
            glyph = "!" if event.transport_error or (event.status or 0) >= 400 else ("✓" if self.unicode else "OK")
            status = f"HTTP {event.status}" if event.status else "failed"
            self._draw(f"{glyph} {self.label} {elapsed:.1f}s | IN {format_bytes(event.bytes_received)} | OUT {format_bytes(event.bytes_sent)} | {status}", elapsed, failed=event.transport_error)

    def clear(self) -> None:
        with self.lock:
            self.active = False
            if self.row_visible:
                self.stream.write("\r\033[2K")
                self.stream.flush()
                self.row_visible = False

    def warning(self, message: str) -> None:
        self.clear()
        print(f"Warning: {message}", file=self.stream)

    def notice(self, message: str) -> None:
        if not self.quiet and not self.json_mode:
            self.clear()
            print(message, file=self.stream, flush=True)

    def close(self) -> None:
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)
        self.clear()

    def footer(self, network: dict) -> None:
        if self.quiet or self.json_mode or not self.ui["show_net_usage"] or not network["requests"]:
            return
        incoming, outgoing = network["bytes_received"], network["bytes_sent"]
        print(f"[net] {network['requests']} req | IN {format_bytes(incoming)} | OUT {format_bytes(outgoing)} | total {format_bytes(incoming + outgoing)} ({network['total_elapsed_ms'] / 1000:.1f}s)", file=self.stream)
