import httpx2
import anthropic
import pytest

from app.ingest import ingest

SECRET_L3 = "임원 성과급 재원은 영업이익의 9퍼센트"
SECRET_L2 = "팀장은 성과급 배분율을 조정할 수 있다"
QUESTION = "임원 성과급 재원은 영업이익의 몇 퍼센트?"

DOC = f"""# 보상 정책

## 성과급 안내 {{level=1}}
성과급은 연 1회 지급한다.

## 급여일 {{level=1}}
급여는 매월 25일이다.

## 휴가 {{level=1}}
연차는 15일이다.

## 식대 {{level=1}}
식대는 월 20만원이다.

## 팀 성과급 {{level=2}}
{SECRET_L2}

## 임원 성과급 {{level=3}}
{SECRET_L3}
"""


@pytest.fixture(autouse=True)
def documents(db_path, embedder, tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.md").write_text(DOC, encoding="utf-8")
    ingest(db_path, folder, embedder)


def ask(client, headers, **extra):
    return client.post("/api/ask", json={"question": QUESTION, **extra}, headers=headers)


def test_exec_gets_the_best_matching_chunk_first(client, login):
    # 하위 등급에서 이 청크가 빠지는 이유가 유사도가 아니라 권한임을 보여주는 기준점
    chunks = ask(client, login("exec")).json()["chunks"]
    assert chunks[0]["content"] == SECRET_L3
    assert chunks[0]["min_level"] == 3


@pytest.mark.parametrize("username, level", [("staff", 1), ("manager", 2)])
def test_user_never_gets_chunks_above_their_level(client, login, username, level):
    chunks = ask(client, login(username)).json()["chunks"]
    assert max(c["min_level"] for c in chunks) == level


def test_results_are_filled_from_allowed_chunks(client, login):
    # 검색 후에 걸러냈다면 4개보다 적게 나온다
    assert len(ask(client, login("staff")).json()["chunks"]) == 4


def test_forbidden_text_never_reaches_claude_or_the_response(client, login, claude):
    r = ask(client, login("staff"))
    sent = str(claude.requests[-1])
    assert "성과급은 연 1회 지급한다." in sent
    for secret in (SECRET_L2, SECRET_L3):
        assert secret not in sent
        assert secret not in r.text


def test_answer_is_returned_with_chunks(client, login):
    body = ask(client, login("exec")).json()
    assert body["answer"] == "가짜 답변 [1]"
    assert body["answer_error"] is None


def test_level_in_request_body_is_rejected(client, login):
    assert ask(client, login("staff"), level=3).status_code == 422


def test_blank_question_is_rejected(client, login):
    r = client.post("/api/ask", json={"question": "   "}, headers=login("staff"))
    assert r.status_code == 422


def test_ask_requires_login(client, claude):
    assert ask(client, {}).status_code == 401
    assert claude.requests == []


def test_no_readable_chunks_skips_claude(client, login, claude, db_path):
    from app import db
    with db.connect(db_path) as conn:
        conn.execute("DELETE FROM chunks WHERE min_level = 1")
    body = ask(client, login("staff")).json()
    assert body["chunks"] == []
    assert body["answer"]
    assert claude.requests == []


REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def status_error(cls, code):
    return cls("secret detail", response=httpx2.Response(code, request=REQUEST), body=None)


@pytest.mark.parametrize("error, hint", [
    (status_error(anthropic.AuthenticationError, 401), "인증"),
    (status_error(anthropic.RateLimitError, 429), "한도"),
    (status_error(anthropic.InternalServerError, 500), "500"),
    (anthropic.APIConnectionError(request=REQUEST), "연결"),
])
def test_claude_failure_still_returns_chunks(client, login, claude, error, hint):
    claude.error = error
    r = ask(client, login("staff"))
    body = r.json()
    assert r.status_code == 200
    assert len(body["chunks"]) == 4
    assert body["answer"].startswith("관련 원문을 그대로")
    assert hint in body["answer_error"]
    assert "secret detail" not in r.text


def test_missing_credentials_still_returns_chunks(db_path, embedder, monkeypatch, tmp_path):
    # 실제 SDK가 인증 정보 없이 내는 예외를 그대로 사용한다
    from fastapi.testclient import TestClient
    from app.api import create_app
    from tests.conftest import SECRET

    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path))

    def no_network(request):
        raise AssertionError("네트워크 호출이 일어나면 안 된다")

    sdk = anthropic.Anthropic(
        http_client=httpx2.Client(transport=httpx2.MockTransport(no_network)), max_retries=0
    )
    c = TestClient(create_app(db_path=db_path, secret=SECRET, embedder=embedder, claude=sdk,
                              min_score=-1, margin=2))
    token = c.post("/api/login", json={"username": "staff", "password": "demo-staff"}).json()["access_token"]
    body = ask(c, {"Authorization": f"Bearer {token}"}).json()
    assert len(body["chunks"]) == 4
    assert "인증" in body["answer_error"]


def test_refusal_is_reported(client, login, claude):
    claude.stop_reason = "refusal"
    body = ask(client, login("staff")).json()
    assert body["answer"].startswith("관련 원문을 그대로")
    assert "거절" in body["answer_error"]


def test_truncated_answer_is_shown_with_a_notice(client, login, claude):
    claude.stop_reason = "max_tokens"
    body = ask(client, login("staff")).json()
    assert body["answer"] == "가짜 답변 [1]"
    assert "잘렸" in body["answer_error"]
