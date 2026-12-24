import zlib
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import db
from app.auth import hash_password
from app.api import create_app

SECRET = "test-secret-that-is-long-enough-for-hs256"


def password_for(username):
    return f"demo-{username}"


class FakeEmbedder:
    """글자 2개 단위 겹침으로 유사도를 흉내 내는 결정적 임베딩."""

    def embed(self, texts):
        out = np.zeros((len(texts), 512), dtype=np.float32)
        for row, text in zip(out, texts):
            for a, b in zip(text, text[1:]):
                row[zlib.crc32((a + b).encode()) % 512] += 1
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


class FakeClaude:
    """마지막 요청을 기록하고 정해진 응답이나 예외를 돌려준다."""

    def __init__(self):
        self.requests = []
        self.stop_reason = "end_turn"
        self.error = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[
                SimpleNamespace(type="thinking", thinking=""),
                SimpleNamespace(type="text", text="가짜 답변 [1]"),
            ],
        )


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.db"
    with db.connect(path) as conn:
        db.init_schema(conn)
        for username, name, level in [
            ("staff", "이사원", 1), ("manager", "김매니저", 2), ("exec", "박임원", 3),
        ]:
            conn.execute(
                "INSERT INTO users (username, name, password_hash, level) VALUES (?,?,?,?)",
                (username, name, hash_password(password_for(username)), level),
            )
    return path


@pytest.fixture
def embedder():
    return FakeEmbedder()


@pytest.fixture
def claude():
    return FakeClaude()


@pytest.fixture
def client(db_path, embedder, claude):
    app = create_app(db_path=db_path, secret=SECRET, embedder=embedder, claude=claude,
                     min_score=-1, margin=2)
    return TestClient(app)


@pytest.fixture
def login(client):
    def _login(username):
        r = client.post("/api/login", json={"username": username, "password": password_for(username)})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}
    return _login
