import pytest

from app import db
from app.ingest import ingest

DOC = """# 보상 정책

## 급여일 {level=1}
급여는 매월 25일이다.

## 팀 성과급 {level=2}
팀 성과급 비밀 기준
"""


@pytest.fixture(autouse=True)
def documents(db_path, embedder, tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.md").write_text(DOC, encoding="utf-8")
    ingest(db_path, folder, embedder)


def ask(client, headers, question="팀 성과급 기준", **extra):
    r = client.post("/api/ask", json={"question": question, **extra}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def chunk_id(db_path, section):
    with db.connect(db_path) as conn:
        return conn.execute("SELECT id FROM chunks WHERE section = ?", (section,)).fetchone()[0]


def set_level(db_path, username, level):
    with db.connect(db_path) as conn:
        conn.execute("UPDATE users SET level = ? WHERE username = ?", (level, username))


def history(client, headers, chat_id):
    return client.get(f"/api/chats/{chat_id}", headers=headers)


def test_questions_are_grouped_into_a_chat(client, login):
    headers = login("manager")
    first = ask(client, headers)
    ask(client, headers, "급여일 언제", chat_id=first["chat_id"])
    assert client.get("/api/chats", headers=headers).json() == [
        {"id": first["chat_id"], "title": "팀 성과급 기준"}
    ]
    messages = history(client, headers, first["chat_id"]).json()
    assert [m["question"] for m in messages] == ["팀 성과급 기준", "급여일 언제"]
    assert messages[0]["answer"] == "가짜 답변 [1]"
    # [1] 인용이 가리키는 청크가 다시 열었을 때도 같아야 한다
    assert [c["id"] for c in messages[0]["chunks"]] == [c["id"] for c in first["chunks"]]


def test_demotion_hides_past_answer_and_sources(client, login, db_path):
    headers = login("manager")
    chat_id = ask(client, headers)["chat_id"]
    set_level(db_path, "manager", 1)
    r = history(client, headers, chat_id)
    message = r.json()[0]
    assert message["hidden"] is True
    assert (message["answer"], message["answer_error"], message["chunks"]) == (None, None, [])
    assert "비밀 기준" not in r.text and "가짜 답변" not in r.text

    set_level(db_path, "manager", 2)
    assert history(client, headers, chat_id).json()[0]["answer"] == "가짜 답변 [1]"


def test_level_change_while_answering_hides_the_answer(client, login, claude, db_path):
    headers = login("manager")
    create = claude.beta.messages.create

    def demote_then_answer(**kwargs):
        set_level(db_path, "manager", 1)
        return create(**kwargs)

    claude.beta.messages.create = demote_then_answer
    body = ask(client, headers)
    assert body["hidden"] is True
    assert body["answer"] is None and body["chunks"] == []


def test_answer_from_removed_chunks_is_hidden(client, login, db_path):
    headers = login("manager")
    chat_id = ask(client, headers)["chat_id"]
    with db.connect(db_path) as conn:
        conn.execute("DELETE FROM chunks")
    assert history(client, headers, chat_id).json()[0]["hidden"] is True


def test_reingest_clears_history(client, login, db_path, embedder, tmp_path):
    ask(client, login("manager"))
    ingest(db_path, tmp_path / "docs", embedder)
    assert client.get("/api/chats", headers=login("manager")).json() == []


@pytest.mark.parametrize("other", ["staff", "exec"])
def test_nobody_else_can_read_or_extend_a_chat(client, login, other):
    chat_id = ask(client, login("manager"))["chat_id"]
    headers = login(other)
    assert history(client, headers, chat_id).status_code == 404
    r = client.post("/api/ask", json={"question": "급여일", "chat_id": chat_id}, headers=headers)
    assert r.status_code == 404
    assert client.get("/api/chats", headers=headers).json() == []


def test_citation_is_checked_again_and_forbidden_looks_missing(client, login, db_path):
    headers = login("manager")
    link = f"/api/chunks/{chunk_id(db_path, '팀 성과급')}"
    assert client.get(link, headers=headers).json()["content"] == "팀 성과급 비밀 기준"
    set_level(db_path, "manager", 1)
    forbidden = client.get(link, headers=headers)
    missing = client.get("/api/chunks/999999", headers=headers)
    assert forbidden.status_code == missing.status_code == 404
    assert forbidden.json() == missing.json()
