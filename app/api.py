from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from app import auth, db
from app.answer import generate_answer
from app.search import MARGIN, MIN_SCORE, search

INDEX = Path(__file__).parent / "static" / "index.html"
bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


class AskRequest(BaseModel):
    # 등급 같은 다른 필드를 본문으로 넣으면 무시하지 않고 거부한다.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)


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

    @app.post("/api/login")
    def login(body: LoginRequest):
        with db.connect(db_path) as conn:
            user = auth.authenticate(conn, body.username, body.password)
        if user is None:
            raise HTTPException(401, "아이디 또는 비밀번호가 올바르지 않습니다.")
        return {"access_token": auth.issue_token(user["id"], secret), "token_type": "bearer"}

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        return {"username": user["username"], "name": user["name"], "level": user["level"]}

    @app.post("/api/ask")
    def ask(body: AskRequest, user=Depends(current_user)):
        with db.connect(db_path) as conn:
            chunks = search(conn, embedder, body.question, user["level"], min_score, margin)
        answer, answer_error = generate_answer(claude, model, body.question, chunks)
        return {"answer": answer, "answer_error": answer_error, "chunks": chunks}

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX)

    return app
