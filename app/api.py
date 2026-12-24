import json
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from app import auth, db
from app.answer import generate_answer
from app.search import MARGIN, MIN_SCORE, read_chunks, search, search_by_keyword

INDEX = Path(__file__).parent / "static" / "index.html"
ADMIN_LEVEL = 3
bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


class AskRequest(BaseModel):
    # 등급 같은 다른 필드를 본문으로 넣으면 무시하지 않고 거부한다.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    chat_id: int | None = None


class LevelRequest(BaseModel):
    level: int = Field(ge=1, le=3)


def create_app(*, db_path, secret, embedder, claude, model="claude-opus-5-6",
               min_score=MIN_SCORE, margin=MARGIN):
    app = FastAPI(title="JWT 권한별 RAG PoC")

    def current_user(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ):
        user = None
        if credentials:
            with db.connect(db_path) as conn:
                user = auth.user_from_token(conn, credentials.credentials, secret)
        if user is None:
            raise HTTPException(
                401, "로그인이 필요합니다.", headers={"WWW-Authenticate": "Bearer"}
            )
        return user

    def admin_user(user=Depends(current_user)):
        if user["level"] < ADMIN_LEVEL:
            raise HTTPException(403, "관리자만 쓸 수 있습니다.")
        return user

    def check_chat_owner(conn, chat_id, user_id):
        row = conn.execute(
            "SELECT 1 FROM chats WHERE id = ? AND user_id = ?", (chat_id, user_id)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "대화를 찾을 수 없습니다.")

    def show_message(conn, message, user_id):
        """지금 권한으로 근거를 다시 읽는다. 하나라도 못 읽으면 답변까지 가린다."""
        level = conn.execute("SELECT level FROM users WHERE id = ?", (user_id,)).fetchone()[0]
        ids = json.loads(message["chunk_ids"])
        chunks = read_chunks(conn, ids, level)
        hidden = len(chunks) != len(ids)
        return {
            "id": message["id"],
            "chat_id": message["chat_id"],
            "question": message["question"],
            "hidden": hidden,
            "answer": None if hidden else message["answer"],
            "answer_error": None if hidden else message["answer_error"],
            "chunks": [] if hidden else chunks,
        }

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX, headers={"Cache-Control": "no-cache"})

    @app.post("/api/login")
    def login(body: LoginRequest):
        with db.connect(db_path) as conn:
            user = auth.authenticate(conn, body.username, body.password)
        if user is None:
            raise HTTPException(401, "아이디 또는 비밀번호가 올바르지 않습니다.")
        return {"access_token": auth.issue_token(user, secret), "token_type": "bearer"}

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        info = {key: user[key] for key in ("username", "name", "level", "token_level")}
        return {**info, "llm": claude is not None}

    @app.post("/api/ask")
    def ask(body: AskRequest, user=Depends(current_user)):
        with db.connect(db_path) as conn:
            if body.chat_id is not None:
                check_chat_owner(conn, body.chat_id, user["id"])
            if claude is None:
                chunks = search_by_keyword(conn, body.question, user["level"])
            else:
                chunks = search(conn, embedder, body.question, user["level"], min_score, margin)
        # Claude를 기다리는 동안에는 DB를 잡고 있지 않는다.
        answer, answer_error = generate_answer(claude, model, body.question, chunks)

        with db.connect(db_path) as conn:
            chat_id = body.chat_id
            if chat_id is None:
                chat_id = conn.execute(
                    "INSERT INTO chats (user_id, title) VALUES (?, ?)",
                    (user["id"], body.question[:40]),
                ).lastrowid
            message_id = conn.execute(
                "INSERT INTO messages (chat_id, question, answer, answer_error, chunk_ids) "
                "VALUES (?,?,?,?,?)",
                (chat_id, body.question, answer, answer_error,
                 json.dumps([c["id"] for c in chunks])),
            ).lastrowid
            message = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            # 답변을 만드는 사이 권한이 바뀌었을 수 있으니, 지난 대화를 볼 때와 같은 검사를 거친다.
            shown = show_message(conn, message, user["id"])
        # 유사도는 벡터 검색에만 있다.
        scores = {c["id"]: c["score"] for c in chunks if "score" in c}
        shown["chunks"] = [
            {**c, "score": scores[c["id"]]} if c["id"] in scores else c for c in shown["chunks"]
        ]
        return shown

    @app.get("/api/chats")
    def list_chats(user=Depends(current_user)):
        with db.connect(db_path) as conn:
            rows = conn.execute(
                "SELECT id, title FROM chats WHERE user_id = ? ORDER BY id DESC LIMIT 30",
                (user["id"],),
            ).fetchall()
        return [dict(r) for r in rows]

    @app.get("/api/chats/{chat_id}")
    def read_chat(chat_id: int, user=Depends(current_user)):
        with db.connect(db_path) as conn:
            check_chat_owner(conn, chat_id, user["id"])
            messages = conn.execute(
                "SELECT * FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)
            ).fetchall()
            return [show_message(conn, m, user["id"]) for m in messages]

    @app.get("/api/chunks/{chunk_id}")
    def read_chunk(chunk_id: int, user=Depends(current_user)):
        with db.connect(db_path) as conn:
            chunks = read_chunks(conn, [chunk_id], user["level"])
        if not chunks:
            # 없는 번호와 권한 없는 번호에 똑같이 답해, 있다는 사실도 알려 주지 않는다.
            raise HTTPException(404, "자료를 찾을 수 없습니다.")
        return chunks[0]

    @app.get("/api/admin/permissions")
    def permissions(admin=Depends(admin_user)):
        with db.connect(db_path) as conn:
            users = conn.execute("SELECT id, username, name, level FROM users ORDER BY id").fetchall()
            sections = conn.execute(
                "SELECT min(id) AS id, document, section, min(min_level) AS level "
                "FROM chunks GROUP BY document, section ORDER BY min(id)"
            ).fetchall()
        return {"users": [dict(r) for r in users], "sections": [dict(r) for r in sections]}

    @app.patch("/api/admin/users/{user_id}")
    def change_user_level(user_id: int, body: LevelRequest, admin=Depends(admin_user)):
        if user_id == admin["id"]:
            raise HTTPException(400, "자기 자신의 권한은 바꿀 수 없습니다.")
        with db.connect(db_path) as conn:
            changed = conn.execute(
                "UPDATE users SET level = ? WHERE id = ?", (body.level, user_id)
            ).rowcount
        if not changed:
            raise HTTPException(404, "사용자를 찾을 수 없습니다.")
        return {"id": user_id, "level": body.level}

    @app.patch("/api/admin/sections/{chunk_id}")
    def change_section_level(chunk_id: int, body: LevelRequest, admin=Depends(admin_user)):
        # 긴 섹션은 여러 청크이므로 SQL 한 문장으로 함께 바꾼다.
        with db.connect(db_path) as conn:
            changed = conn.execute(
                "UPDATE chunks SET min_level = ? WHERE (document, section) = "
                "(SELECT document, section FROM chunks WHERE id = ?)",
                (body.level, chunk_id),
            ).rowcount
        if not changed:
            raise HTTPException(404, "섹션을 찾을 수 없습니다.")
        return {"id": chunk_id, "level": body.level, "changed_chunks": changed}

    return app
