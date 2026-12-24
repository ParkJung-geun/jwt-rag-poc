import time

import jwt
import pytest

from app import db
from tests.conftest import SECRET, password_for


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def claims(**extra):
    now = int(time.time())
    return {"sub": "1", "iat": now, "exp": now + 60, **extra}


def test_login_token_identifies_the_user(client, login):
    r = client.get("/api/me", headers=login("manager"))
    assert r.status_code == 200
    assert r.json() == {"username": "manager", "name": "김매니저", "level": 2, "token_level": 2, "llm": True}


def test_token_records_level_and_expiry(client):
    r = client.post("/api/login", json={"username": "exec", "password": password_for("exec")})
    payload = jwt.decode(r.json()["access_token"], SECRET, algorithms=["HS256"])
    assert set(payload) == {"sub", "level", "iat", "exp"}
    assert payload["level"] == 3
    assert payload["exp"] - payload["iat"] == 30 * 60


def test_level_written_in_token_is_not_trusted(client):
    # 서명이 맞아도 권한은 DB 값이다. 1번 유저는 일반 등급이다.
    token = jwt.encode(claims(level=3), SECRET, "HS256")
    body = client.get("/api/me", headers=bearer(token)).json()
    assert (body["level"], body["token_level"]) == (1, 3)


def test_wrong_password_and_unknown_user_look_the_same(client):
    a = client.post("/api/login", json={"username": "staff", "password": "wrong"})
    b = client.post("/api/login", json={"username": "nobody", "password": "wrong"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_valid_handmade_token_is_accepted(client):
    # 아래 거부 테스트들이 엉뚱한 이유로 통과하지 않는지 보는 기준점
    assert client.get("/api/me", headers=bearer(jwt.encode(claims(), SECRET, "HS256"))).status_code == 200


def _no_exp():
    c = claims()
    del c["exp"]
    return c


@pytest.mark.parametrize("token", [
    pytest.param(jwt.encode(claims(), "another-secret-that-is-long-enough!!", "HS256"), id="forged"),
    pytest.param(jwt.encode(claims(exp=int(time.time()) - 10), SECRET, "HS256"), id="expired"),
    pytest.param(jwt.encode(claims(), None, "none"), id="alg-none"),
    pytest.param(jwt.encode(_no_exp(), SECRET, "HS256"), id="no-exp"),
    pytest.param(jwt.encode(claims(sub="999"), SECRET, "HS256"), id="unknown-user"),
    pytest.param(jwt.encode(claims(sub="abc"), SECRET, "HS256"), id="non-numeric-sub"),
    pytest.param("garbage", id="garbage"),
])
def test_bad_token_is_rejected(client, token):
    assert client.get("/api/me", headers=bearer(token)).status_code == 401


def test_missing_token_is_rejected(client):
    assert client.get("/api/me").status_code == 401


def test_level_change_applies_to_already_issued_token(client, login, db_path):
    headers = login("exec")
    with db.connect(db_path) as conn:
        conn.execute("UPDATE users SET level = 1 WHERE username = 'exec'")
    assert client.get("/api/me", headers=headers).json()["level"] == 1
