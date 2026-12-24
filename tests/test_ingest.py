import pytest

from app import db
from app.ingest import DocumentError, ingest, parse_document

DOC = """# 보상 정책

## 급여일 {level=1}
급여는 매월 25일에 지급한다.

## 성과급 {level=2}
팀 성과급은 평가 등급으로 정한다.
"""


def test_each_section_keeps_its_own_level():
    chunks = parse_document(DOC)
    assert [(c.document, c.section, c.min_level) for c in chunks] == [
        ("보상 정책", "급여일", 1), ("보상 정책", "성과급", 2),
    ]
    assert chunks[0].content == "급여는 매월 25일에 지급한다."


def test_long_section_is_split_and_every_piece_keeps_the_level():
    paragraphs = [f"{i}번 문단 " + "가" * 200 for i in range(4)]
    chunks = parse_document("# 문서\n\n## 긴 섹션 {level=3}\n" + "\n\n".join(paragraphs))
    assert len(chunks) > 1
    assert {c.min_level for c in chunks} == {3}
    assert "\n\n".join(c.content for c in chunks) == "\n\n".join(paragraphs)


@pytest.mark.parametrize("text", [
    pytest.param("# 문서\n\n## 표기 없음\n내용", id="missing"),
    pytest.param("# 문서\n\n## 범위 밖 {level=4}\n내용", id="out-of-range"),
    pytest.param("# 문서\n\n## 숫자 아님 {level=high}\n내용", id="not-a-number"),
    pytest.param("# 문서\n등급 없는 머리말\n\n## 섹션 {level=1}\n내용", id="text-before-section"),
    pytest.param("# 문서\n\n## 공개 {level=1}\n내용\n### 비밀 {level=3}\n비밀 내용", id="level-on-subheading"),
    pytest.param("# 문서\n\n## 공개 {level=1}\n내용\n##비밀 {level=3}\n비밀 내용", id="heading-without-space"),
    pytest.param("## 섹션 {level=1}\n내용", id="no-title"),
])
def test_unclear_level_is_an_error_not_public(text):
    with pytest.raises(DocumentError):
        parse_document(text)


def test_ingest_can_run_twice_without_duplicates(db_path, embedder, tmp_path):
    (tmp_path / "a.md").write_text(DOC, encoding="utf-8")
    ingest(db_path, tmp_path, embedder)
    ingest(db_path, tmp_path, embedder)
    with db.connect(db_path) as conn:
        assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 2


def test_one_bad_document_leaves_existing_chunks_untouched(db_path, embedder, tmp_path):
    (tmp_path / "a.md").write_text(DOC, encoding="utf-8")
    ingest(db_path, tmp_path, embedder)
    (tmp_path / "b.md").write_text("# 나쁜 문서\n\n## 표기 없음\n내용", encoding="utf-8")
    with pytest.raises(DocumentError, match="b.md"):
        ingest(db_path, tmp_path, embedder)
    with db.connect(db_path) as conn:
        assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 2


def test_ingest_creates_demo_users_that_can_log_in(tmp_path, embedder):
    from app.auth import authenticate
    from app.ingest import DEMO_USERS

    (tmp_path / "a.md").write_text(DOC, encoding="utf-8")
    ingest(tmp_path / "new.db", tmp_path, embedder)
    with db.connect(tmp_path / "new.db") as conn:
        levels = [authenticate(conn, u.username, u.password)["level"] for u in DEMO_USERS]
    assert levels == [1, 2, 3]
