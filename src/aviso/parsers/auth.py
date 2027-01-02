"""Recognize bounded auth actions without evaluating server JavaScript."""

from __future__ import annotations

import ast
import json
import re
from urllib.parse import urljoin, urlsplit

from aviso.errors import AuthenticationRequired, SessionExpired, UnexpectedResponse, VerificationRequired
from aviso.parsers.account import Document


def require_session(response) -> None:
    """Recognize login/verification responses without treating every 403 as expiry."""
    location = response.header("Location")
    expired = (response.status == 401
               or urlsplit(response.url).path in ("/login", "/2fa")
               or (location and urlsplit(urljoin(response.url, location)).path in ("/login", "/2fa"))
               or re.search(r'''id\s*=\s*["'](?:login-form|two-fa-form)["']''', response.text))
    if expired:
        raise SessionExpired("Sesi AVISO berakhir; login ulang diperlukan.")
    if response.status == 403:
        raise AuthenticationRequired("AVISO menolak akses (HTTP 403).")


def form_fields(html: str, form_id: str) -> dict:
    try:
        form = next(n for n in Document(html).root.nodes() if n.tag == "form" and n.attrs.get("id") == form_id)
    except StopIteration as exc:
        raise UnexpectedResponse("Form autentikasi yang diharapkan tidak ditemukan.") from exc
    if any(n.attrs.get("data-sitekey") or n.attrs.get("data-sitekey-v3") for n in form.nodes()):
        raise VerificationRequired("AVISO meminta CAPTCHA; alur otomatis dihentikan.")
    return {n.attrs["name"]: n.attrs.get("value", "") for n in form.nodes()
            if n.tag == "input" and n.attrs.get("type") == "hidden" and n.attrs.get("name")}


def auth_reply(raw: bytes) -> str:
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise UnexpectedResponse("Respons login kosong/tidak dikenal; login belum terbukti berhasil.") from exc
    if not isinstance(value, dict) or not isinstance(value.get("code"), str):
        raise UnexpectedResponse("Format respons autentikasi berubah.")
    code = value["code"]
    if re.search(r"captcha|recaptcha", code, re.I):
        raise VerificationRequired("AVISO meminta CAPTCHA; alur otomatis dihentikan.")
    if value.get("status") is not True:
        raise AuthenticationRequired("Login atau kode verifikasi ditolak oleh AVISO.")
    match = re.search(r"(?:window\.)?(?:document\.)?location\.(?:replace|assign)\(\s*(\x27(?:\\.|[^\x27\\])*\x27|\x22(?:\\.|[^\x22\\])*\x22)\s*\)", code)
    if not match:
        raise UnexpectedResponse("Tindakan autentikasi belum dikenali; JavaScript server tidak dijalankan.")
    try:
        target = ast.literal_eval(match.group(1)).replace("\\/", "/")
        parsed = urlsplit(urljoin("https://aviso.bz/", target))
    except (SyntaxError, ValueError, AttributeError) as exc:
        raise UnexpectedResponse("Redirect autentikasi tidak valid.") from exc
    if parsed.scheme != "https" or parsed.netloc != "aviso.bz" or parsed.query or parsed.fragment:
        raise UnexpectedResponse("Redirect autentikasi keluar kontrak yang diizinkan.")
    if parsed.path not in ("/", "/tasks", "/2fa"):
        raise UnexpectedResponse("Tujuan autentikasi belum didukung.")
    return parsed.path
