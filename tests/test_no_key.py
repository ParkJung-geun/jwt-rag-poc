import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.ingest import ingest
from tests.conftest import SECRET, password_for

DOC = """# 보상 정책

## 성과급 지급 {level=1}
성과급 지급은 2월이다.

## 급여일 {level=1}
급여는 25일이다.

## 팀 성과급 기준 {level=2}
성과급 기준 비밀
"""


class NoEmbedder:
    def embed(self, texts):
        raise AssertionError("키가 없을 때는 임베딩 검색을 쓰지 않는다")


@pytest.fixture
def keyless(db_path, embedder, tmp_path):
    (tmp_path / "a.md").write_text(DOC, encoding="utf-8")
    ingest(db_path, tmp_path, embedder)
    client = TestClient(create_app(db_path=db_path, secret=SECRET, embedder=NoEmbedder(), claude=None))

    def ask(username, question):
        r = client.post("/api/login", json={"username": username, "password": password_for(username)})
        client.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
        r = client.post("/api/ask", json={"question": question})
        assert r.status_code == 200, r.text
        return r.json()

    ask.client = client
    return ask


def test_keyword_matches_are_ranked_and_permission_filtered(keyless):
    staff = keyless("staff", "성과급 기준 알려줘")
    assert [c["section"] for c in staff["chunks"]] == ["성과급 지급"]
    assert "비밀" not in str(staff)
    manager = keyless("manager", "성과급 기준 알려줘")
    assert [c["section"] for c in manager["chunks"]] == ["팀 성과급 기준", "성과급 지급"]


def test_answer_is_an_excerpt_of_the_top_two_chunks(keyless):
    body = keyless("manager", "성과급 기준 알려줘")
    assert body["answer"] == (
        "관련 원문을 그대로 보여 드립니다.\n\n"
        "팀 성과급 기준: 성과급 기준 비밀 [1]\n\n"
        "성과급 지급: 성과급 지급은 2월이다. [2]"
    )
    assert body["answer_error"] is None


def test_weak_or_no_overlap_finds_nothing(keyless):
    # 7개 조각 중 1개만 겹치면 30%에 못 미친다
    for question in ("급여 수준이 어떻게 되나요", "날씨"):
        body = keyless("exec", question)
        assert body["chunks"] == []
        assert "찾을 수 없습니다" in body["answer"]


def test_me_reports_whether_llm_is_used(keyless, client, login):
    keyless("staff", "급여일")
    assert keyless.client.get("/api/me").json()["llm"] is False
    assert client.get("/api/me", headers=login("staff")).json()["llm"] is True
