import pytest

from app import db
from app.ingest import ingest

DOC = "# 문서\n\n## 긴 섹션 {level=1}\n" + "가" * 400 + "\n\n" + "나" * 400


@pytest.fixture(autouse=True)
def documents(db_path, embedder, tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.md").write_text(DOC, encoding="utf-8")
    ingest(db_path, folder, embedder)


def permissions(client, headers):
    return client.get("/api/admin/permissions", headers=headers)


def user_id(client, login, username):
    users = permissions(client, login("exec")).json()["users"]
    return next(u["id"] for u in users if u["username"] == username)


@pytest.mark.parametrize("username", ["staff", "manager"])
def test_only_top_level_can_use_admin_api(client, login, username):
    headers = login(username)
    assert permissions(client, headers).status_code == 403
    assert client.patch("/api/admin/users/1", json={"level": 3}, headers=headers).status_code == 403
    assert client.patch("/api/admin/sections/1", json={"level": 1}, headers=headers).status_code == 403


def test_permissions_list_has_no_password_hash(client, login):
    body = permissions(client, login("exec")).json()
    assert set(body["users"][0]) == {"id", "username", "name", "level"}
    assert [(s["section"], s["level"]) for s in body["sections"]] == [("긴 섹션", 1)]


def test_admin_changes_a_users_level(client, login):
    headers = login("manager")
    target = user_id(client, login, "manager")
    r = client.patch(f"/api/admin/users/{target}", json={"level": 1}, headers=login("exec"))
    assert r.status_code == 200
    assert client.get("/api/me", headers=headers).json()["level"] == 1


def test_section_level_change_covers_every_piece(client, login, db_path):
    section = permissions(client, login("exec")).json()["sections"][0]["id"]
    r = client.patch(f"/api/admin/sections/{section}", json={"level": 3}, headers=login("exec"))
    assert r.json()["changed_chunks"] == 2
    with db.connect(db_path) as conn:
        assert {r[0] for r in conn.execute("SELECT min_level FROM chunks")} == {3}


def test_admin_cannot_change_own_level(client, login):
    me = user_id(client, login, "exec")
    r = client.patch(f"/api/admin/users/{me}", json={"level": 1}, headers=login("exec"))
    assert r.status_code == 400


@pytest.mark.parametrize("path, level, status", [
    ("/api/admin/users/999", 1, 404),
    ("/api/admin/sections/999", 1, 404),
    ("/api/admin/users/1", 4, 422),
    ("/api/admin/sections/1", 0, 422),
])
def test_bad_admin_requests(client, login, path, level, status):
    r = client.patch(path, json={"level": level}, headers=login("exec"))
    assert r.status_code == status
