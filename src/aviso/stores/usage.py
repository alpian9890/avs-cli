"""Daily application HTTP estimates, separated by reporting timezone."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aviso.errors import AvsError, ConfigError
from aviso.paths import RuntimePaths
from aviso.telemetry import COUNTERS, add_counters, empty_counters
from aviso.utils.files import file_lock, read_json, write_json


def reporting_zone(name: str):
    if name == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name == "Asia/Jakarta":
            return timezone(timedelta(hours=7), "WIB")
        raise ConfigError("Timezone usage tidak tersedia.") from None


class UsageStore:
    def __init__(self, paths: RuntimePaths, zone: str = "Asia/Jakarta", retention: int = 30):
        if zone.startswith("/") or any(p in ("", ".", "..") for p in zone.split("/")):
            raise ConfigError("Timezone usage tidak valid.")
        self.base = paths.data / "usage"
        self.directory = self.base.joinpath(*zone.split("/"))
        self.zone_name, self.zone, self.retention = zone, reporting_zone(zone), retention

    def today(self) -> date:
        return datetime.now(self.zone).date()

    def _empty(self, day: date) -> dict:
        return {"schema_version": 1, "date": day.isoformat(), "timezone": self.zone_name,
                "measurement": "http_estimate_v1", **empty_counters(), "by_command": {}, "_writers": {}}

    @staticmethod
    def _check_counters(counters: dict) -> None:
        if not isinstance(counters, dict) or any(type(counters.get(k)) is not int or counters[k] < 0 for k in COUNTERS):
            raise AvsError("Counter usage rusak; file asli dipertahankan.")

    def read_day(self, day: date) -> dict:
        try:
            value = read_json(self.directory / (day.isoformat() + ".json"))
        except FileNotFoundError:
            return self._empty(day)
        if (value.get("schema_version") != 1 or value.get("date") != day.isoformat()
                or value.get("timezone") != self.zone_name or value.get("measurement") != "http_estimate_v1"):
            raise AvsError("Metadata usage tidak valid; file asli dipertahankan.")
        self._check_counters(value)
        if not isinstance(value.get("by_command"), dict) or not isinstance(value.get("_writers"), dict):
            raise AvsError("Struktur usage tidak valid.")
        for entry in value["by_command"].values():
            self._check_counters(entry)
        if any(type(n) is not int or n < 0 for n in value["_writers"].values()):
            raise AvsError("Cursor usage tidak valid.")
        return value

    def commit(self, writer: str, command: str, events: list[tuple[int, datetime, dict]]) -> None:
        if command not in ("login", "status", "usage", "useragent", "install", "uninstall", "env", "start"):
            raise ValueError("Usage command must be a fixed command name")
        buckets: dict[date, list] = {}
        for sequence, completed_at, counters in events:
            buckets.setdefault(completed_at.astimezone(self.zone).date(), []).append((sequence, counters))
        with file_lock(self.base / ".usage.lock"):
            for day, records in buckets.items():
                current = self.read_day(day)
                cursor = current["_writers"].get(writer, 0)
                for sequence, counters in sorted(records):
                    if sequence <= cursor:
                        continue
                    self._check_counters(counters)
                    add_counters(current, counters)
                    by_command = current["by_command"].setdefault(command, empty_counters())
                    add_counters(by_command, counters)
                    cursor = sequence
                current["_writers"][writer] = cursor
                current["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                write_json(self.directory / (day.isoformat() + ".json"), current)
            cutoff = self.today() - timedelta(days=self.retention - 1)
            for path in self.directory.glob("*.json"):
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", path.name) or path.is_symlink():
                    continue
                try:
                    old_day = date.fromisoformat(path.stem)
                    if old_day < cutoff:
                        self.read_day(old_day)  # Preserve corrupt or foreign records.
                        path.unlink()
                except (ValueError, AvsError):
                    continue

    def report(self, *, selected_date: str | None = None, days: int = 1) -> dict:
        try:
            end = date.fromisoformat(selected_date) if selected_date else self.today()
            if selected_date and (len(selected_date) != 10 or end.isoformat() != selected_date):
                raise ValueError
            if not 1 <= days <= 365:
                raise ValueError
        except ValueError as exc:
            raise ConfigError("Tanggal harus YYYY-MM-DD dan jumlah hari 1–365.") from exc
        totals = empty_counters()
        records = []
        for offset in reversed(range(days)):
            record = self.read_day(end - timedelta(days=offset))
            add_counters(totals, record)
            records.append({k: v for k, v in record.items() if not k.startswith("_")})
        return {"measurement": "http_estimate_v1", "timezone": self.zone_name,
                "directory": str(self.directory), "from": records[0]["date"], "to": end.isoformat(),
                "totals": {**totals, "total_bytes": totals["bytes_received"] + totals["bytes_sent"]},
                "days": records}
