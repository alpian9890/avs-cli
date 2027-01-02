"""Keep server wording while removing secrets and active terminal/HTML content."""
from __future__ import annotations

import html
import os
import re
from urllib.parse import quote, quote_plus, urlsplit

from aviso.parsers.account import Document


class Messages:
    def __init__(self, jar=None):
        self.jar = jar
        self.secrets = set()
        for key in ("AVISO_EMAIL", "AVISO_PASSWORD", "AVISO_2FA_CODE"):
            self.add(os.environ.get(key))

    def add(self, *values):
        for value in values:
            if value is not None and str(value):
                self.secrets.update((str(value), quote(str(value), safe=""), quote_plus(str(value))))

    def text(self, value: str, limit: int = 1600) -> str:
        value = html.unescape(str(value)[:65536])
        # This public UI preference is often "1"; it is not an auth credential.
        secrets = self.secrets | {c.value for c in self.jar or []
                                  if c.value and c.name != "show_instruction_view"}
        for secret in sorted(secrets, key=len, reverse=True):
            value = value.replace(secret, "[redacted]")
        value = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", " ", value, flags=re.S | re.I)
        value = html.unescape(re.sub(r"<[^>]*>", " ", value))
        for secret in sorted(secrets, key=len, reverse=True):
            value = value.replace(secret, "[redacted]")
        value = re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\))", "", value)
        value = "".join(c for c in value if c.isprintable() or c.isspace())
        def redact_url(match):
            try:
                parsed = urlsplit(match.group())
                return parsed.scheme + "://" + (parsed.hostname or "[url]") + "/[url]"
            except ValueError:
                return "[url]"
        value = re.sub(r'https?://[^\s<>"\']+', redact_url, value)
        value = re.sub(r"\b(?:[A-Za-z0-9_-]{32,}|[a-fA-F0-9]{24,})\b", "[redacted]", value)
        value = re.sub(r"(?i)\b(password|authorization|cookie|sid|token|hash|secret)\s*[:=]\s*[^\s,;]+", r"\1=[redacted]", value)
        value = " ".join(value.split())
        return value[:limit] + ("… [truncated]" if len(value) > limit else "")

    def error_page(self, body: str) -> str:
        for node in Document(body).root.nodes():
            classes = node.attrs.get("class", "").split()
            if any(c in classes for c in ("overlay-message--error", "msg-error", "error-message")):
                return self.text(node.text())
        return "Format respons tugas belum dikenali."
