"""Bounded public-page visits, with a separate connection pool and no cookies."""
from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from aviso.errors import NetworkError, UnexpectedResponse
from aviso.telemetry import AttemptMetrics
from aviso.transport import CountingHTTPConnection, DNSCache, FastHTTPSConnection


@dataclass(frozen=True)
class VisitResult:
    ok: bool
    statuses: tuple[int, ...]
    content_types: tuple[str, ...]


def unwrap_target(url):
    parsed = urlsplit(url)
    if parsed.hostname == "href.li" and parsed.path in ("", "/"):
        target = unquote(parsed.query)
        if target.startswith(("https://", "http://")):
            return target
    return url


class TargetClient:
    def __init__(self, settings, tracker, progress, jar=None, *, connection_factory=None):
        self.settings, self.tracker, self.progress, self.jar = settings, tracker, progress, jar
        self.cache = DNSCache(settings.http["dns_cache_ttl_seconds"])
        self.context = ssl.create_default_context()
        self.context.set_alpn_protocols(["http/1.1"])
        self.connection_factory = connection_factory

    def _addresses(self, host, port):
        addresses = []
        families = [socket.AF_INET] if self.settings.http["prefer_ipv4"] else [socket.AF_UNSPEC]
        if self.settings.http["ipv6_fallback"] and socket.AF_UNSPEC not in families:
            families.append(socket.AF_INET6)
        for family in families:
            try:
                addresses.extend(self.cache.resolve(host, port, family))
            except socket.gaierror:
                pass
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise UnexpectedResponse("Tujuan task harus memakai alamat internet publik.")
        return addresses

    def _connection(self, parsed, addresses):
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if self.connection_factory:
            return self.connection_factory(parsed)
        if parsed.scheme == "https":
            return FastHTTPSConnection(parsed.hostname, port, self.settings.http, self.cache, self.context)
        connection = CountingHTTPConnection(parsed.hostname, port, timeout=self.settings.http["connect_timeout_seconds"])
        started, error = time.monotonic(), None
        for family, socktype, protocol, _name, address in addresses:
            budget = self.settings.http["connect_timeout_seconds"] - (time.monotonic() - started)
            if budget <= 0:
                break
            raw = socket.socket(family, socktype, protocol)
            raw.settimeout(budget)
            try:
                raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                raw.connect(address)
                raw.settimeout(self.settings.http["read_timeout_seconds"])
                connection.sock = raw
                return connection
            except OSError as exc:
                raw.close()
                error = exc
        raise error or TimeoutError("Target connection budget exhausted")

    def touch(self, url, *, resource=False):
        url = unwrap_target(url)
        statuses, kinds = [], []
        for _hop in range(6):
            try:
                parsed = urlsplit(url)
                port = parsed.port or (443 if parsed.scheme == "https" else 80)
            except ValueError as exc:
                raise UnexpectedResponse("URL tujuan task tidak valid.") from exc
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or len(url) > 16384 or any(ord(c) < 32 for c in url):
                raise UnexpectedResponse("URL tujuan task tidak valid.")
            if any(c.value and len(c.value) >= 6 and c.value in url for c in self.jar or []):
                raise UnexpectedResponse("URL target memuat nilai sesi akun; kunjungan dihentikan.")
            # Resolve before connecting; the same cache pins the HTTPS addresses.
            addresses = self._addresses(parsed.hostname, port)
            label = "resource " + parsed.hostname if resource else "target " + parsed.hostname
            self.progress.start("GET", label, 0)
            started, received, sent, status, partial, conn = time.monotonic(), 0, 0, None, False, None
            failed = False
            try:
                conn = self._connection(parsed, addresses)
                conn.request("GET", urlunsplit(("", "", parsed.path or "/", parsed.query, "")), headers={
                    "User-Agent": self.settings.user_agent, "Accept": "*/*" if resource else "text/html,application/xhtml+xml,*/*;q=0.5",
                    "Accept-Encoding": "identity", "Connection": "close"})
                sent = conn.sent
                if conn.sock is not None:
                    self.progress.connected("IPv6" if conn.sock.family == socket.AF_INET6 else "IPv4", False)
                response = conn.getresponse()
                status = response.status
                received = len(f"HTTP/1.1 {status} {response.reason}\r\n".encode("latin-1", "replace"))
                received += sum(len(f"{k}: {v}\r\n".encode("latin-1", "replace")) for k, v in response.headers.items()) + 2
                kind = (response.getheader("Content-Type") or "").lower()
                if kind.startswith(("audio/", "video/")):
                    raise UnexpectedResponse("Target adalah media; client hanya mengunjungi halaman HTTP.")
                redirect = response.getheader("Location")
                if not redirect:
                    try:
                        received += len(response.read(1024))
                    except http.client.IncompleteRead as exc:
                        received += len(exc.partial)
                        partial = True
                        raise
                    partial = response.length not in (None, 0)
                statuses.append(status)
                kinds.append(kind)
                if status in (301, 302, 303, 307, 308) and redirect:
                    url = urljoin(url, redirect)
                    continue
                return VisitResult(200 <= status < 300, tuple(statuses), tuple(kinds))
            except (OSError, http.client.HTTPException) as exc:
                failed = True
                raise NetworkError("Kunjungan target HTTP gagal; tidak ada replay otomatis.") from exc
            finally:
                if conn is not None:
                    sent = conn.sent
                    conn.close()
                event = AttemptMetrics(received, sent, round((time.monotonic() - started) * 1000),
                                       status, partial=partial, transport_error=failed)
                self.tracker.record(event)
                self.progress.finish(event)
                self.tracker.flush()
        raise UnexpectedResponse("Redirect target melebihi batas enam hop.")
