from datetime import timedelta

import jwt
import pytest

from app.core.config import settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_and_verify():
    hashed = hash_password("Secret123")
    assert hashed != "Secret123"
    assert verify_password("Secret123", hashed)
    assert not verify_password("wrong", hashed)


def test_hashes_are_salted():
    assert hash_password("Secret123") != hash_password("Secret123")


def test_verify_password_handles_garbage_hash():
    assert verify_password("x", "not-a-bcrypt-hash") is False


def test_token_roundtrip():
    token = create_access_token(42)
    payload = decode_access_token(token)
    assert payload["sub"] == "42"
    assert payload["type"] == "access"


def test_expired_token_rejected():
    token = create_access_token(1, expires_delta=timedelta(seconds=-5))
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


def test_token_signed_with_other_key_rejected():
    forged = jwt.encode({"sub": "1", "type": "access"}, "other-key", algorithm=settings.ALGORITHM)
    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(forged)


def test_wrong_token_type_rejected():
    token = jwt.encode({"sub": "1", "type": "refresh"}, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token)
