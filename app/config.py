import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DB_PATH = ROOT / "poc.db"
DATA_DIR = ROOT / "data"
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL") or "claude-opus-5-6"
# 없으면 실행할 때마다 새로 만든다. 이 경우 서버를 재시작하면 다시 로그인해야 한다.
JWT_SECRET = os.getenv("JWT_SECRET") or secrets.token_urlsafe(48)
if len(JWT_SECRET.encode()) < 32:
    raise RuntimeError("JWT_SECRET은 32바이트 이상이어야 합니다.")
