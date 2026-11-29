"""Data & Storage: export (no paths, no secrets), backups, staged restore applied at the next start."""

import json
import sqlite3

from app.services import backup as bk


def test_export_backup_and_restore_cycle(client, tmp_path):
    cfg = client.app.state.config
    client.post("/api/tasks", json={"title": "Keep me"})
    info = client.get("/api/data/info").json()
    assert info["counts"]["tasks"] == 1 and info["backups"] == [] and info["restore_pending"] is False

    ex = client.get("/api/data/export")
    assert "attachment" in ex.headers["content-disposition"]
    data = json.loads(ex.content)
    assert data["app"] == "sudoai" and data["tables"]["tasks"][0]["title"] == "Keep me"

    b = client.post("/api/data/backup").json()
    assert b["name"].startswith("sudoai-backup-")
    raw = client.get(f"/api/data/backups/{b['name']}").content
    assert raw[:15] == b"SQLite format 3"
    assert client.get("/api/data/backups/..%2Fsudoai.db").status_code == 404  # no path tricks

    assert client.post("/api/data/restore", content=b"not a database").status_code == 422
    r = client.post("/api/data/restore", content=raw).json()
    assert r["staged"] and r["counts"]["tasks"] == 1
    assert client.get("/api/data/info").json()["restore_pending"] is True
    client.delete("/api/data/restore")
    assert client.get("/api/data/info").json()["restore_pending"] is False


def test_pending_restore_is_applied_and_old_db_kept(tmp_path):
    db = tmp_path / "sudoai.db"
    for path, title in ((db, "current"), (tmp_path / "other.db", "from backup")):
        con = sqlite3.connect(path)
        for t in bk.REQUIRED_TABLES:
            con.execute(f'CREATE TABLE "{t}" (id INTEGER PRIMARY KEY, title TEXT)')
        con.execute("INSERT INTO tasks (title) VALUES (?)", (title,))
        con.commit()
        con.close()
    bk.stage_restore((tmp_path / "other.db").read_bytes(), tmp_path)
    assert bk.apply_pending_restore(db, tmp_path) is True
    con = sqlite3.connect(db)
    assert con.execute("SELECT title FROM tasks").fetchone()[0] == "from backup"
    con.close()
    kept = list((tmp_path / "backups").glob("sudoai-before-restore-*.db"))
    assert len(kept) == 1 and bk.apply_pending_restore(db, tmp_path) is False
