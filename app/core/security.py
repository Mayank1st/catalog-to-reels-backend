"""Password hashes, the key that signs the session cookie, and the one-time token of the start form."""
import hashlib
import secrets
from functools import cache

from itsdangerous import BadSignature, URLSafeSerializer

from app.core.config import settings


# ---------- Passwords ----------

def hash_password(password: str, salt: str | None = None) -> str:
    """Returns "salt$hash". A new password gets a new random salt."""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    return f"{salt}${digest.hex()}"


def is_password_correct(password: str, stored: str) -> bool:
    """Hash the typed password with the stored salt, and compare the two."""
    salt = stored.split("$")[0]
    return secrets.compare_digest(hash_password(password, salt), stored)


# ---------- Session cookie ----------

@cache
def get_session_key() -> str:
    """Made on first start and kept in data/, out of git."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    path = settings.data_dir / "session.key"
    if not path.exists():
        path.touch(mode=0o600)  # only this user may read it
        path.write_text(secrets.token_hex(32))
    return path.read_text()


# ---------- Run token: one per opened start form ----------

def _get_run_token_signer() -> URLSafeSerializer:
    return URLSafeSerializer(get_session_key(), salt="run-token")


def create_run_token(brand_id: int) -> str:
    random_part = secrets.token_urlsafe(12)
    return _get_run_token_signer().dumps([brand_id, random_part])


def is_run_token_valid(token: str, brand_id: int) -> bool:
    """We signed it, and it was made for this brand."""
    try:
        token_brand_id, _ = _get_run_token_signer().loads(token)
    except BadSignature:
        return False
    return token_brand_id == brand_id
