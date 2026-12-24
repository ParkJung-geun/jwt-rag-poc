from app import config
from app.ingest import parse_document


def test_page_is_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]


def test_page_never_inserts_raw_html():
    html = (config.ROOT / "app/static/index.html").read_text(encoding="utf-8")
    for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "localStorage"):
        assert unsafe not in html


def test_sample_documents_cover_every_level():
    chunks = [
        c for p in config.DATA_DIR.glob("*.md") for c in parse_document(p.read_text(encoding="utf-8"))
    ]
    assert {c.min_level for c in chunks} == {1, 2, 3}


def test_compare_script_shows_the_leak_and_changes_nothing(db_path, embedder, tmp_path):
    from compare_token_level import compare
    from app import db
    from app.ingest import ingest

    (tmp_path / "a.md").write_text(
        "# 문서\n\n## 공개 {level=1}\n가\n\n## 팀장용 {level=2}\n나", encoding="utf-8"
    )
    ingest(db_path, tmp_path, embedder)
    trusting_token, reading_db = compare(db_path)
    assert [s for _, s, _ in trusting_token] == ["공개", "팀장용"]
    assert [s for _, s, _ in reading_db] == ["공개"]
    with db.connect(db_path) as conn:
        assert conn.execute("SELECT level FROM users WHERE username='manager'").fetchone()[0] == 2
