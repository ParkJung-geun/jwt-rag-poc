"""비밀번호 검증과 JWT 발급/검증.

JWT는 "누구인지"만 증명한다. 등급은 담지 않고 요청마다 DB에서 읽으므로,
강등이나 승급이 이미 발급된 토큰에도 바로 반영된다.
"""
import time

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

ALGORITHM = "HS256"
TOKEN_TTL_SECONDS = 30 * 60

_hasher = PasswordHasher()
# 없는 아이디도 해시 검증을 거치게 해 응답 시간으로 아이디 존재를 추측하지 못하게 한다.
_DUMMY_HASH = _hasher.hash("dummy")


def hash_password(password):
    return _hasher.hash(password)


def authenticate(conn, username, password):
    """맞으면 유저 행, 틀리면 None."""
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    try:
        _hasher.verify(user["password_hash"] if user else _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return None
    return user


def issue_token(user_id, secret):
    now = int(time.time())
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + TOKEN_TTL_SECONDS}, secret, ALGORITHM
    )


def user_from_token(conn, token, secret):
    """유효한 토큰이면 현재 유저 행, 아니면 None."""
    try:
        payload = jwt.decode(
            token, secret, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]}
        )
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, ValueError):
        return None
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
