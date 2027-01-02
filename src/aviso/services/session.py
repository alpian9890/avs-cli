"""Bounded automatic session renewal without prompting or replaying mutations."""
from __future__ import annotations

import http.cookiejar
import os

from aviso.errors import AuthenticationRequired, SessionExpired, VerificationRequired
from aviso.services.auth import AuthService
from aviso.stores.credentials import credential_pair
from aviso.stores.session import SessionStore
from aviso.utils.files import read_json


class SessionService:
    def __init__(self, settings, client, *, on_relogin=lambda: None):
        self.settings, self.client, self.on_relogin = settings, client, on_relogin
        self.store = SessionStore(settings.paths)
        self.attempted = False

    def verified(self):
        # A later expiry in a long-running task loop gets its own bounded attempt.
        self.attempted = False

    def load(self):
        try:
            return self.store.load(self.settings.user_agent)
        except SessionExpired:
            try:
                previous = read_json(self.settings.paths.data / "account.json")
            except FileNotFoundError:
                previous = {}
            return self.renew(expected_account_id=previous.get("id"))

    def renew(self, *, expected_account_id=None):
        if self.attempted:
            raise SessionExpired("Sesi belum aktif setelah login ulang; request login tidak diulang lagi.")
        email, password = credential_pair(self.settings.paths)
        if not email or not password or len(email) > 320 or len(password) > 4096:
            raise SessionExpired("Sesi tidak aktif dan credential belum lengkap; set AVISO_EMAIL dan AVISO_PASSWORD atau jalankan avs login.")
        self.attempted = True
        self.on_relogin()
        service = AuthService(self.settings, self.client)
        code = os.environ.get("AVISO_2FA_CODE")
        pending = None
        try:
            _jar, pending = self.store.load(self.settings.user_agent, pending=True)
        except AuthenticationRequired:
            pass
        if pending and pending.get("email") == email and pending.get("persist_credentials") is False:
            if not code:
                raise VerificationRequired("Login ulang menunggu kode email; set AVISO_2FA_CODE lalu ulangi command, atau gunakan avs login --verify.")
            service.verify(code, expected_account_id=expected_account_id)
        else:
            self.client.jar = http.cookiejar.MozillaCookieJar()
            result = service.start(email, password, persist_credentials=False,
                                   expected_account_id=expected_account_id)
            if result.get("verification_required"):
                if not code:
                    raise VerificationRequired("Login ulang memerlukan kode email; set AVISO_2FA_CODE lalu ulangi command, atau gunakan avs login --verify.")
                service.verify(code, expected_account_id=expected_account_id)
        jar, metadata = self.store.load(self.settings.user_agent)
        if expected_account_id is not None and metadata.get("id") != expected_account_id:
            raise AuthenticationRequired("Identitas akun berubah setelah login ulang; runner dihentikan.")
        self.client.jar = jar
        return jar, metadata
