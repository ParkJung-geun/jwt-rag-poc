"""실제 설정을 연결한 서버: python -m uvicorn app.main:app"""
import anthropic

from app import config
from app.api import create_app
from app.embedding import LocalEmbedder

if not config.DB_PATH.exists():
    raise RuntimeError("먼저 'python -m app.ingest'로 문서를 적재하세요.")

app = create_app(
    db_path=config.DB_PATH,
    secret=config.JWT_SECRET,
    embedder=LocalEmbedder(),
    claude=anthropic.Anthropic(timeout=60),
    model=config.CLAUDE_MODEL,
)
