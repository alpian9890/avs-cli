"""Same-origin cookie-aware HTTP operations with shared progress and accounting."""

from __future__ import annotations

import http.client
import http.cookiejar
import ssl
import time
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field

from aviso.errors import NetworkError, UnexpectedResponse
from aviso.telemetry import AttemptMetrics
from aviso.transport import PersistentTransport

ORIGIN = "https://aviso.bz"


@dataclass
class Response:
    status: int
    body: bytes
    url: str
    headers: dict = field(default_factory=dict, repr=False)

    def header(self, name: str) -> str | None:
        return next((v for k, v in self.headers.items() if k.lower() == name.lower()), None)

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class CookieResponse:
    def __init__(self, headers):
        self.headers = headers

    def info(self):
        return self.headers


def decode_body(data: bytes, encoding: str) -> bytes:
    if encoding in ("", "identity"):
        return data
    if encoding not in ("gzip", "deflate"):
        raise UnexpectedResponse("Kompresi respons belum didukung.")
    for window in ([16 + zlib.MAX_WBITS] if encoding == "gzip" else [zlib.MAX_WBITS, -zlib.MAX_WBITS]):
        try:
            decoder = zlib.decompressobj(window)
            result = decoder.decompress(data, 8_388_609)
            if len(result) > 8_388_608 or decoder.unconsumed_tail or not decoder.eof:
                raise UnexpectedResponse("Respons terkompresi rusak atau terlalu besar.")
            return result
        except zlib.error:
            continue
    raise UnexpectedResponse("Respons terkompresi tidak valid.")


class Client:
    def __init__(self, settings, tracker, progress, *, jar=None, transport=None,
                 origin: str = ORIGIN):
        self.settings, self.tracker, self.progress = settings, tracker, progress
        self.jar = jar if jar is not None else http.cookiejar.MozillaCookieJar()
        self.transport = transport if transport is not None else PersistentTransport(settings.http)
        self.origin = origin.rstrip("/")

    def close(self) -> None:
        self.transport.close()

    def _url(self, path: str) -> str:
        target = urllib.parse.urljoin(self.origin + "/", path)
        parsed, allowed = urllib.parse.urlsplit(target), urllib.parse.urlsplit(self.origin)
        if (parsed.scheme, parsed.hostname, parsed.port) != (allowed.scheme, allowed.hostname, allowed.port) or parsed.username or parsed.password:
            raise UnexpectedResponse("Redirect keluar origin AVISO diblokir.")
        if parsed.scheme != "https" and parsed.hostname not in ("127.0.0.1", "::1"):
            raise UnexpectedResponse("Kredensial hanya boleh dikirim melalui HTTPS.")
        return target

    def request(self, path: str, *, data: dict | None = None, ajax: bool = False,
                referer: str = "/login", replay_safe: bool = True,
                follow_redirects: bool = True) -> Response:
        url = self._url(path)
        method = "POST" if data is not None else "GET"
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        retry_budget = self.settings.http["get_retries"] if method == "GET" and replay_safe else 0
        retries_used, redirects = 0, 0
        try:
            while True:
                parsed = urllib.parse.urlsplit(url)
                target = parsed.path or "/"
                if parsed.query:
                    target += "?" + parsed.query
                headers = {
                    "User-Agent": self.settings.user_agent, "Accept": "*/*",
                    "Accept-Language": "ru,en;q=0.9", "Accept-Encoding": "gzip, deflate",
                    "Connection": "keep-alive" if self.settings.http["keep_alive"] else "close",
                }
                if data is not None:
                    headers.update({"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                                    "Origin": self.origin, "Referer": self._url(referer)})
                if ajax:
                    headers["X-Requested-With"] = "XMLHttpRequest"
                cookie_request = urllib.request.Request(url, headers=headers, method=method)
                self.jar.add_cookie_header(cookie_request)
                if cookie_request.get_header("Cookie"):
                    headers["Cookie"] = cookie_request.get_header("Cookie")
                label = parsed.path or "/"
                if self.origin != ORIGIN:
                    label = parsed.hostname + label
                self.progress.start(method, label, retries_used)
                started = time.monotonic()
                try:
                    wire = self.transport.exchange(parsed.hostname, parsed.port or 443, method,
                                                   target, headers, body, self.progress.connected)
                except (OSError, http.client.HTTPException, KeyboardInterrupt) as exc:
                    event = AttemptMetrics(self.transport.last_received, self.transport.last_sent,
                        round((time.monotonic() - started) * 1000), self.transport.last_status,
                        retry=retries_used > 0, partial=self.transport.last_partial, transport_error=True)
                    self.tracker.record(event)
                    self.progress.finish(event)
                    if isinstance(exc, KeyboardInterrupt):
                        raise
                    if isinstance(exc, ssl.SSLCertVerificationError):
                        raise NetworkError("Verifikasi sertifikat TLS gagal.") from exc
                    if retries_used < retry_budget:
                        retries_used += 1
                        time.sleep(self.settings.http["retry_backoff_seconds"] * retries_used)
                        continue
                    raise NetworkError("Request HTTPS gagal; periksa koneksi. POST tidak dikirim ulang otomatis.") from exc
                event = AttemptMetrics(wire.received, wire.sent, round((time.monotonic() - started) * 1000),
                                       wire.status, retry=retries_used > 0)
                self.tracker.record(event)
                self.progress.finish(event)
                self.jar.extract_cookies(CookieResponse(wire.headers), cookie_request)
                location = wire.headers.get("Location")
                if follow_redirects and wire.status in (301, 302, 303, 307, 308) and location:
                    if method != "GET" or redirects >= 5:
                        raise UnexpectedResponse("Redirect POST atau terlalu banyak redirect ditolak.")
                    url = self._url(urllib.parse.urljoin(url, location))
                    redirects += 1
                    continue
                if wire.status >= 500 and retries_used < retry_budget:
                    retries_used += 1
                    time.sleep(self.settings.http["retry_backoff_seconds"] * retries_used)
                    continue
                decoded = decode_body(wire.body, (wire.headers.get("Content-Encoding") or "").lower().strip())
                return Response(wire.status, decoded, url, dict(wire.headers))
        finally:
            self.tracker.flush()
