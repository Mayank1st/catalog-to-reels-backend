"""Passwords: only a bcrypt hash is saved, and only the right password matches it."""
from app.core.security import hash_password, is_password_correct


def test_only_the_right_password_matches():
    password_hash = hash_password("pinecrate-demo")
    assert password_hash.startswith("$2b$")
    assert is_password_correct("pinecrate-demo", password_hash)
    assert not is_password_correct("lowtide-demo", password_hash)


def test_the_same_password_gets_a_different_hash_each_time():
    assert hash_password("secret") != hash_password("secret")


def test_a_password_too_long_for_bcrypt_is_wrong_and_not_an_error():
    assert not is_password_correct("x" * 73, hash_password("secret"))
