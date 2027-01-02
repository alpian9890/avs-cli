"""Read authenticated account information using a matching stored session."""

from datetime import datetime, timezone

from aviso.errors import AuthenticationRequired, NetworkError, SessionExpired
from aviso.parsers.account import parse_account
from aviso.parsers.auth import require_session
from aviso.services.session import SessionService
from aviso.stores.session import SessionStore


def account_status(settings, client, *, on_relogin=lambda: None) -> dict:
    store = SessionStore(settings.paths)
    sessions = SessionService(settings, client, on_relogin=on_relogin)
    client.jar, metadata = sessions.load()
    while True:
        response = client.request("/")
        try:
            require_session(response)
        except SessionExpired:
            client.jar, metadata = sessions.renew(expected_account_id=metadata.get("id"))
            continue
        if response.status != 200:
            raise NetworkError(f"Informasi akun memberi HTTP {response.status}.")
        account = parse_account(response.text)
        break
    if metadata.get("id") != account["id"]:
        raise AuthenticationRequired("Identitas cookie berbeda dari metadata akun; login ulang diperlukan.")
    account["email"] = metadata.get("email")
    account["email_source"] = metadata.get("email_source") if account["email"] else None
    store.save(client.jar, {**metadata, **account,
        "verified_at": datetime.now(timezone.utc).isoformat()})
    return account
