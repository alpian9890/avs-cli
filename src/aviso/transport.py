"""IPv4-first DNS, counted HTTP writes, and persistent verified HTTPS."""

from __future__ import annotations

import http.client
import socket
import ssl
import time
from dataclasses import dataclass


class DNSCache:
    def __init__(self, ttl: float):
        self.ttl = ttl
        self.entries: dict[tuple, tuple[float, list]] = {}

    def resolve(self, host: str, port: int, family: int) -> list:
        key = host, port, family
        cached = self.entries.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        values = socket.getaddrinfo(host, port, family, socket.SOCK_STREAM)
        self.entries[key] = time.monotonic() + self.ttl, values
        return values

    def invalidate(self, host: str, port: int, family: int) -> None:
        self.entries.pop((host, port, family), None)


class CountingWrites:
    sent = 0
    partial_send = False

    def send(self, data):
        try:
            super().send(data)
        except OSError:
            self.partial_send = self.sock is not None
            raise
        if isinstance(data, (bytes, bytearray, memoryview)):
            self.sent += len(data)


class CountingHTTPConnection(CountingWrites, http.client.HTTPConnection):
    """Also usable against a loopback HTTP test server."""


class FastHTTPSConnection(CountingWrites, http.client.HTTPSConnection):
    def __init__(self, host: str, port: int, settings: dict, cache: DNSCache, context):
        super().__init__(host, port, timeout=settings["connect_timeout_seconds"], context=context)
        self.settings, self.cache = settings, cache

    def connect(self) -> None:
        settings = self.settings
        families = [socket.AF_INET]
        if settings["ipv6_fallback"]:
            families = [socket.AF_INET, socket.AF_INET6] if settings["prefer_ipv4"] else [socket.AF_UNSPEC]
        started = time.monotonic()
        last_error: OSError | None = None
        for family_index, family in enumerate(families):
            try:
                addresses = self.cache.resolve(self.host, self.port, family)
            except socket.gaierror as exc:
                last_error = exc
                continue
            for address_index, (af, socktype, proto, _canonical, address) in enumerate(addresses):
                remaining = settings["connect_timeout_seconds"] - (time.monotonic() - started)
                if remaining <= 0:
                    raise TimeoutError("Connection budget exhausted")
                raw = socket.socket(af, socktype, proto)
                remaining_candidates = len(addresses) - address_index
                remaining_families = len(families) - family_index - 1
                raw.settimeout(remaining / max(1, remaining_candidates + remaining_families))
                try:
                    raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    raw.connect(address)
                    self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
                    self.sock.settimeout(settings["read_timeout_seconds"])
                    return
                except ssl.SSLCertVerificationError:
                    raw.close()
                    self.sock = None
                    raise
                except OSError as exc:
                    last_error = exc
                    raw.close()
                    self.sock = None
            self.cache.invalidate(self.host, self.port, family)
        raise last_error or OSError("No addresses available")


@dataclass
class WireResponse:
    status: int
    headers: http.client.HTTPMessage
    body: bytes
    received: int
    sent: int


class PersistentTransport:
    def __init__(self, settings: dict, *, connection_factory=None):
        self.settings = settings
        self.cache = DNSCache(settings["dns_cache_ttl_seconds"])
        self.context = ssl.create_default_context()
        self.context.set_alpn_protocols(["http/1.1"])
        self.connection_factory = connection_factory
        self.pool: dict[tuple, tuple[http.client.HTTPConnection, float]] = {}
        self.last_sent = self.last_received = 0
        self.last_partial = False
        self.last_status: int | None = None

    def close(self) -> None:
        for conn, _stamp in self.pool.values():
            conn.close()
        self.pool.clear()

    def exchange(self, host: str, port: int, method: str, target: str,
                 headers: dict, body: bytes | None, connected=lambda _family, _reused: None) -> WireResponse:
        self.last_sent = self.last_received = 0
        self.last_partial, self.last_status = False, None
        key = host, port
        entry = self.pool.pop(key, None)
        reused = False
        if entry and self.settings["keep_alive"] and time.monotonic() - entry[1] < self.settings["keep_alive_idle_seconds"]:
            conn, reused = entry[0], True
        else:
            if entry:
                entry[0].close()
            conn = self.connection_factory(host, port) if self.connection_factory else FastHTTPSConnection(
                host, port, self.settings, self.cache, self.context)
        conn.sent, conn.partial_send = 0, False
        try:
            if conn.sock is not None:
                conn.sock.settimeout(self.settings["read_timeout_seconds"])
            conn.request(method, target, body=body, headers=headers)
            self.last_sent = conn.sent
            if conn.sock is not None:
                connected("IPv6" if conn.sock.family == socket.AF_INET6 else "IPv4", reused)
            response = conn.getresponse()
            self.last_status = response.status
            header_size = len(f"HTTP/1.1 {response.status} {response.reason}\r\n".encode("latin-1", "replace"))
            header_size += sum(len(f"{key}: {value}\r\n".encode("latin-1", "replace")) for key, value in response.headers.items()) + 2
            self.last_received = header_size
            chunks, body_size = [], 0
            while True:
                try:
                    chunk = response.read1(65_536)
                except http.client.IncompleteRead as exc:
                    self.last_received += len(exc.partial)
                    raise
                if not chunk:
                    break
                body_size += len(chunk)
                self.last_received += len(chunk)
                if body_size > 2_097_152:
                    raise http.client.HTTPException("Compressed response exceeds limit")
                chunks.append(chunk)
            if response.length not in (None, 0):
                raise http.client.IncompleteRead(b"", response.length)
            result = WireResponse(response.status, response.headers, b"".join(chunks),
                                  self.last_received, conn.sent)
            if self.settings["keep_alive"] and not response.will_close and conn.sock is not None:
                self.pool[key] = conn, time.monotonic()
            else:
                conn.close()
            return result
        except BaseException:
            self.last_sent = conn.sent
            self.last_partial = bool(conn.partial_send or self.last_received)
            conn.close()
            raise
