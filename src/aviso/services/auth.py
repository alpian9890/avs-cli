"""Login and email verification without executing server-provided JavaScript."""

from __future__ import annotations

import os
import platform
from datetime import datetime, timezone

from aviso.config import ensure_config
from aviso.errors import AuthenticationRequired, NetworkError, UnexpectedResponse
from aviso.parsers.account import parse_account
from aviso.parsers.auth import auth_reply, form_fields
from aviso.stores.credentials import save_credentials
from aviso.stores.session import SessionStore


class AuthService:
    def __init__(self, settings, client):
        self.settings, self.client = settings, client
        self.store = SessionStore(settings.paths)

    def _get(self, path):
        response = self.client.request(path)
        if response.status != 200:
            raise NetworkError(f"Halaman autentikasi memberi HTTP {response.status}.")
        return response

    def _post(self, fields):
        response = self.client.request("/ajax/log_reg.php", data=fields, ajax=True,
                                       referer="/2fa" if fields.get("func") == "2fa" else "/login")
        if response.status != 200:
            raise NetworkError(f"Autentikasi memberi HTTP {response.status}.")
        return auth_reply(response.body)

    def start(self, email: str, password: str, *, save_password: bool = False,
              persist_credentials: bool = True, expected_account_id: int | None = None) -> dict:
        ensure_config(self.settings.paths)
        identifier = self.store.descriptor_id()
        fields = form_fields(self._get("/login").text, "login-form")
        fields.update({
            "func": "login", "username": email, "password": password,
            "murmur": identifier, "murmur2": "", "score": "0", "hashFont": "",
            "userAgent": self.settings.user_agent,
            "platform": platform.system() + " " + platform.machine(), "screenRes": "",
            "langs": "en-US", "gpu": "", "os": platform.system(),
            "osName": platform.system(), "browser": "HTTP client", "timezone": "UTC",
            "memory": "0", "hardwareConcurrency": str(os.cpu_count() or 1),
        })
        route = self._post(fields)
        if route == "/2fa":
            form_fields(self._get("/2fa").text, "two-fa-form")
            self.store.save(self.client.jar, {
                "email": email, "auth_user_agent": self.settings.user_agent,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "persist_credentials": persist_credentials, "expected_account_id": expected_account_id,
            }, pending=True)
            return {"verification_required": True, "method": "email"}
        return self._finish(email, password if save_password else None,
                            persist_credentials=persist_credentials, expected_account_id=expected_account_id)

    def verify(self, code: str, *, password_to_save: str | None = None,
               expected_account_id: int | None = None) -> dict:
        if not code or len(code) > 80 or any(ord(c) < 32 for c in code):
            raise UnexpectedResponse("Kode verifikasi tidak valid.")
        self.client.jar, pending = self.store.load(self.settings.user_agent, pending=True)
        fields = form_fields(self._get("/2fa").text, "two-fa-form")
        fields.update({"func": "2fa", "code": code})
        if self._post(fields) == "/2fa":
            raise UnexpectedResponse("Verifikasi belum selesai; tidak ada pengiriman ulang otomatis.")
        return self._finish(pending["email"], password_to_save,
                            persist_credentials=pending.get("persist_credentials", True),
                            expected_account_id=expected_account_id if expected_account_id is not None else pending.get("expected_account_id"))

    def _finish(self, email: str, password_to_save: str | None, *,
                persist_credentials: bool = True, expected_account_id: int | None = None) -> dict:
        account = parse_account(self._get("/").text)
        if expected_account_id is not None and account["id"] != expected_account_id:
            raise AuthenticationRequired("Login ulang menghasilkan akun berbeda; sesi lama dipertahankan.")
        account.update({"email": email, "email_source": "login"})
        self.store.save(self.client.jar, {
            **account, "auth_user_agent": self.settings.user_agent,
            "verified_at": datetime.now(timezone.utc).isoformat(),
        })
        if persist_credentials:
            save_credentials(self.settings.paths, email, password_to_save)
        return {"verification_required": False, "account": account,
                "password_saved": password_to_save is not None}
