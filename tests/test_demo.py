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
