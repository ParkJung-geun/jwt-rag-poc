"""문서를 등급이 붙은 청크로 나눠 저장한다: python -m app.ingest

섹션 제목에 등급을 적는다:  ## 성과급 산정 기준 {level=2}
등급이 불분명하면 공개로 처리하지 않고 전체 적재를 중단한다.
"""
import re
from dataclasses import dataclass
from pathlib import Path

from app import db
from app.auth import hash_password

MAX_CHARS = 500
SECTION = re.compile(r"^## (?P<name>.+?)\s*\{level=(?P<level>[123])\}\s*$")
# 등급을 적으려 한 흔적(소제목, 오타)이 본문으로 섞이면 상위 섹션의 등급으로 노출된다.
SUSPICIOUS = re.compile(r"^##(?!#)|\{\s*level", re.IGNORECASE)


class DocumentError(ValueError):
    pass


@dataclass(frozen=True)
class Chunk:
    document: str
    section: str
    content: str
    min_level: int

    @property
    def text_to_embed(self):
        return f"{self.document} - {self.section}\n{self.content}"


@dataclass(frozen=True)
class DemoUser:
    username: str
    name: str
    level: int

    @property
    def password(self):
        return f"demo-{self.username}"


DEMO_USERS = [
    DemoUser("staff", "Lee", 1),
    DemoUser("manager", "Kim", 2),
    DemoUser("exec", "Park", 3),
]


def _split(text):
    """문단 경계를 지키며 MAX_CHARS 안팎으로 나눈다."""
    pieces = []
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        if pieces and len(pieces[-1]) + len(paragraph) + 2 <= MAX_CHARS:
            pieces[-1] += "\n\n" + paragraph
        else:
            pieces.append(paragraph)
    return [p for p in pieces if p.strip()]


def parse_document(text):
    lines = text.strip().splitlines()
    if not lines or not lines[0].startswith("# "):
        raise DocumentError("첫 줄은 '# 문서 제목'이어야 합니다.")
    title = lines[0][2:].strip()

    sections = []  # (이름, 등급, 본문 줄 목록)
    for number, line in enumerate(lines[1:], start=2):
        if match := SECTION.match(line):
            sections.append((match["name"], int(match["level"]), []))
        elif SUSPICIOUS.search(line):
            raise DocumentError(
                f"{number}번째 줄의 등급이 불분명합니다. '## 제목 {{level=1~3}}' 형식이어야 합니다: {line}"
            )
        elif sections:
            sections[-1][2].append(line)
        elif line.strip():
            raise DocumentError(f"{number}번째 줄이 등급이 있는 섹션에 속하지 않습니다: {line}")

    return [
        Chunk(title, name, piece, level)
        for name, level, body in sections
        for piece in _split("\n".join(body))
    ]


def ingest(db_path, folder, embedder):
    """폴더의 문서로 청크를 교체하고 시연 유저를 초기 상태로 되돌린다."""
    chunks = []
    for path in sorted(Path(folder).glob("*.md")):
        try:
            chunks += parse_document(path.read_text(encoding="utf-8-sig"))
        except DocumentError as error:
            raise DocumentError(f"{path.name}: {error}") from error
    if not chunks:
        raise DocumentError(f"{folder}에 적재할 내용이 없습니다.")
    vectors = embedder.embed([c.text_to_embed for c in chunks])

    with db.connect(db_path) as conn:
        db.init_schema(conn)
        # 청크가 새로 만들어지므로 그 청크를 근거로 한 대화도 지운다.
        conn.execute("DELETE FROM messages")
        conn.execute("DELETE FROM chats")
        conn.execute("DELETE FROM chunks")
        conn.executemany(
            "INSERT INTO chunks (document, section, content, min_level, embedding) VALUES (?,?,?,?,?)",
            [
                (c.document, c.section, c.content, c.min_level, v.astype("float32").tobytes())
                for c, v in zip(chunks, vectors, strict=True)
            ],
        )
        conn.executemany(
            """INSERT INTO users (username, name, password_hash, level) VALUES (?,?,?,?)
               ON CONFLICT (username) DO UPDATE SET
                 name = excluded.name, password_hash = excluded.password_hash, level = excluded.level""",
            [(u.username, u.name, hash_password(u.password), u.level) for u in DEMO_USERS],
        )
    return len(chunks)


if __name__ == "__main__":
    from app import config
    from app.embedding import LocalEmbedder

    count = ingest(config.DB_PATH, config.DATA_DIR, LocalEmbedder())
    print(f"청크 {count}개와 시연 유저 {len(DEMO_USERS)}명을 저장했습니다: {config.DB_PATH}")
