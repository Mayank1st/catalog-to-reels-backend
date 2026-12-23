"""Password hashes, the key that signs the session cookie, and the one-time token of the start form."""
import hashlib
import secrets
from functools import cache

from itsdangerous import BadSignature, URLSafeSerializer

from app.core.config import settings


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def password_ok(password: str, stored: str) -> bool:
    return secrets.compare_digest(hash_password(password, stored.split("$")[0]), stored)


@cache
def session_key() -> str:
    """Made on first start and kept in data/, out of git."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    path = settings.data_dir / "session.key"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_hex(32))
    return path.read_text()


def _run_tokens() -> URLSafeSerializer:
    return URLSafeSerializer(session_key(), salt="run-token")


def new_run_token(brand_id: int) -> str:
    return _run_tokens().dumps([brand_id, secrets.token_urlsafe(12)])


def run_token_ok(token: str, brand_id: int) -> bool:
    try:
        return _run_tokens().loads(token)[0] == brand_id
    except BadSignature:
        return False
