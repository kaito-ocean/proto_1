"""Data export, backups and restore.

- Export: your own records as JSON (no secrets: tokens live in the macOS Keychain, never in the database).
- Backup: a consistent copy of the SQLite database made with SQLite's online backup (safe while running).
- Restore: a backup is checked, then put in place at the next start (the current database is kept as a backup).
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from app.db import models

EXPORT_TABLES = ["tasks", "events", "courses", "assignments", "notes", "habits", "habit_logs", "habit_sessions", "video_categories", "saved_videos", "goals", "memories",
                 "conversations", "messages", "academic_lectures", "academic_grades", "academic_flashcards",
                 "academic_study_sessions", "settings"]
KEEP_BACKUPS = 10
PENDING = "restore-pending.db"
REQUIRED_TABLES = {"tasks", "notes", "courses", "settings"}


def backups_dir(data_dir: Path) -> Path:
    d = data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def folder_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.exists() else 0


def info(db: Session, data_dir: Path, db_path: Path) -> dict:
    names = set(inspect(db.get_bind()).get_table_names())
    counts = {t: db.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() for t in
              ("tasks", "notes", "courses", "assignments", "habits", "goals", "conversations", "academic_documents",
               "academic_lectures") if t in names}
    backups = sorted(backups_dir(data_dir).glob("*.db"), reverse=True)
    return {"data_dir": str(data_dir), "database": str(db_path),
            "database_bytes": db_path.stat().st_size if db_path.exists() else 0,
            "documents_bytes": folder_size(data_dir / "documents"), "lectures_bytes": folder_size(data_dir / "lectures"),
            "backups_bytes": folder_size(data_dir / "backups"), "counts": counts,
            "backups": [{"name": b.name, "bytes": b.stat().st_size,
                         "created": datetime.fromtimestamp(b.stat().st_mtime).isoformat(timespec="seconds")}
                        for b in backups[:KEEP_BACKUPS]],
            "restore_pending": (data_dir / PENDING).exists()}


def export(db: Session) -> bytes:
    names = set(inspect(db.get_bind()).get_table_names())
    out: dict = {"app": "sudoai", "exported_at": datetime.now().isoformat(timespec="seconds"), "tables": {}}
    for t in EXPORT_TABLES:
        if t not in names:
            continue
        rows = db.execute(text(f'SELECT * FROM "{t}"')).mappings().all()
        clean = []
        for r in rows:
            d = dict(r)
            for k in ("audio_path", "path"):  # local file paths mean nothing outside this Mac
                d.pop(k, None)
            clean.append(d)
        out["tables"][t] = clean
    return json.dumps(out, default=str, ensure_ascii=False, indent=1).encode()


def backup(db_path: Path, data_dir: Path, label: str = "backup") -> Path:
    dest = backups_dir(data_dir) / f"sudoai-{label}-{datetime.now():%Y%m%d-%H%M%S}.db"
    src = sqlite3.connect(db_path)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    dest.chmod(0o600)
    for old in sorted(backups_dir(data_dir).glob("sudoai-backup-*.db"), reverse=True)[KEEP_BACKUPS:]:
        old.unlink(missing_ok=True)
    return dest


class RestoreError(Exception):
    pass


def check_backup(path: Path) -> dict:
    """A real proto_1 database? Returns counts; raises RestoreError if not."""
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RestoreError("That backup is damaged (integrity check failed).")
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not REQUIRED_TABLES <= tables:
                raise RestoreError("That file isn't a proto_1 backup.")
            return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in ("tasks", "notes", "courses")}
        finally:
            con.close()
    except sqlite3.DatabaseError:
        raise RestoreError("That file isn't a proto_1 backup (not a database).")


def stage_restore(data: bytes, data_dir: Path) -> dict:
    pending = data_dir / PENDING
    tmp = data_dir / (PENDING + ".tmp")
    tmp.write_bytes(data)
    try:
        counts = check_backup(tmp)
    except RestoreError:
        tmp.unlink(missing_ok=True)
        raise
    tmp.replace(pending)
    pending.chmod(0o600)
    return counts


def cancel_restore(data_dir: Path) -> None:
    (data_dir / PENDING).unlink(missing_ok=True)


def apply_pending_restore(db_path: Path, data_dir: Path) -> bool:
    """At startup, before the database is opened: swap in a staged backup, keeping the old database."""
    pending = data_dir / PENDING
    if not pending.exists():
        return False
    if db_path.exists():
        keep = backups_dir(data_dir) / f"sudoai-before-restore-{datetime.now():%Y%m%d-%H%M%S}.db"
        shutil.copy2(db_path, keep)
        for suffix in ("-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)
    pending.replace(db_path)
    return True
