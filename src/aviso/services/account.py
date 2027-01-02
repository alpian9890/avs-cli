"""Read authenticated account information using a matching stored session."""

from datetime import datetime, timezone

from aviso.errors import AuthenticationRequired, NetworkError
from aviso.parsers.account import parse_account
from aviso.stores.session import SessionStore


def account_status(settings, client) -> dict:
    store = SessionStore(settings.paths)
    client.jar, metadata = store.load(settings.user_agent)
    response = client.request("/")
    if response.status != 200:
        raise NetworkError(f"Informasi akun memberi HTTP {response.status}.")
    account = parse_account(response.text)
    if metadata.get("id") != account["id"]:
        raise AuthenticationRequired("Identitas cookie berbeda dari metadata akun; login ulang diperlukan.")
    account["email"] = metadata.get("email")
    account["email_source"] = metadata.get("email_source") if account["email"] else None
    store.save(client.jar, {**metadata, **account,
        "verified_at": datetime.now(timezone.utc).isoformat()})
    return account
