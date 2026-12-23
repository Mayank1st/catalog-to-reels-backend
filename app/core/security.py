"""Password hashes, the key that signs the session cookie, and the one-time token of the start form."""
import secrets
from functools import cache

import bcrypt
from itsdangerous import BadSignature, URLSafeSerializer

from app.core.config import settings

BCRYPT_ROUNDS = 12  # one more makes a hash take twice as long
BCRYPT_MAX_BYTES = 72


# ---------- Passwords ----------

def hash_password(password: str) -> str:
    """bcrypt puts the cost and a new random salt inside the hash, so one column holds everything."""
    salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    return bcrypt.hashpw(password.encode(), salt).decode()


def is_password_correct(password: str, password_hash: str) -> bool:
    password_bytes = password.encode()
    if len(password_bytes) > BCRYPT_MAX_BYTES:
        return False  # bcrypt refuses longer passwords
    return bcrypt.checkpw(password_bytes, password_hash.encode())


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
