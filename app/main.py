"""실제 설정을 연결한 서버: python -m uvicorn app.main:app"""
import anthropic

from app import config
from app.api import create_app
from app.embedding import LocalEmbedder

if not config.DB_PATH.exists():
    raise RuntimeError("먼저 'python -m app.ingest'로 문서를 적재하세요.")

client = anthropic.Anthropic(timeout=60)
# 키나 로그인 정보가 없으면 키워드 검색 + 원문 발췌로 동작한다.
has_key = bool(client.api_key or client.auth_token or client.credentials)

app = create_app(
    db_path=config.DB_PATH,
    secret=config.JWT_SECRET,
    embedder=LocalEmbedder(),
    claude=client if has_key else None,
    model=config.CLAUDE_MODEL,
)
