"""Folder sandbox for the agent. Only folders listed in Settings → Agent are reachable:
- read:       read and search
- readwrite:  also create, edit, make folders, move/rename, move to Trash (with approval)
- restricted: off limits, even inside an allowed parent folder

Paths are fully resolved (symlinks and "..") before the check, so a link can't lead outside. Editing an
existing file keeps the previous version in the workspace's .history folder; "delete" means moving to the Trash.
"""

from __future__ import annotations

import fnmatch
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from app.agent.settings import AgentSettings, workspace

MAX_READ = 400_000        # bytes read from a text file
MAX_TEXT = 12_000         # characters returned to the model
MAX_WRITE = 500_000
TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".py", ".swift", ".js", ".ts",
            ".html", ".htm", ".css", ".xml", ".tex", ".rtf", ".log", ".ini", ".toml", ".sh", ".c", ".h", ".java",
            ".rb", ".go", ".rs", ".sql", ".r", ".m", ".ipynb"}


class FileError(Exception):
    pass


def ensure_workspace() -> None:
    try:
        workspace().mkdir(parents=True, exist_ok=True)
        readme = workspace() / "README.txt"
        if not readme.exists():
            readme.write_text("proto_1's agent workspace. The agent can create and edit files here.\n"
                              "Add other folders in proto_1 Settings → Agent → Folders.\n")
    except OSError:
        pass


def _rules(s: AgentSettings) -> list[tuple[Path, str]]:
    out = []
    for f in s.folders:
        try:
            out.append((Path(f.path).expanduser().resolve(), f.mode))
        except OSError:
            continue
    return sorted(out, key=lambda x: len(str(x[0])), reverse=True)  # most specific first


def resolve(s: AgentSettings, path: str, need: str = "read") -> Path:
    """Absolute, real path if allowed for `need` (read | write); otherwise FileError with a clear reason."""
    if not path or "\0" in path:
        raise FileError("Give a file or folder path")
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = workspace() / p
    try:
        real = p.resolve()
    except OSError as e:
        raise FileError(f"Couldn't use that path ({e.strerror or e})")
    for root, mode in _rules(s):
        if real == root or root in real.parents:
            if mode == "restricted":
                raise FileError(f"{root} is restricted in Settings → Agent → Folders")
            if need == "write" and mode != "readwrite":
                raise FileError(f"{root} is read-only for the agent")
            return real
    allowed = ", ".join(f"{r} ({m})" for r, m in _rules(s) if m != "restricted") or "none"
    raise FileError(f"The agent can't access {real}. Allowed folders: {allowed}")


def in_workspace(p: Path) -> bool:
    w = workspace().resolve()
    return p == w or w in p.parents


def display(p: Path) -> str:
    home = str(Path.home())
    return "~" + str(p)[len(home):] if str(p).startswith(home) else str(p)


# ---------------------------------------------------------------- reading

def list_folder(s: AgentSettings, path: str) -> dict:
    p = resolve(s, path or str(workspace()))
    if not p.is_dir():
        raise FileError("That isn't a folder")
    items = []
    for e in sorted(p.iterdir(), key=lambda x: x.name.lower())[:200]:
        if e.name.startswith("."):
            continue
        try:
            st = e.stat()
        except OSError:
            continue
        items.append({"name": e.name, "type": "folder" if e.is_dir() else "file",
                      **({"size": st.st_size} if e.is_file() else {}),
                      "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})
    return {"folder": display(p), "items": items}


def read_file(s: AgentSettings, path: str) -> dict:
    p = resolve(s, path)
    if not p.is_file():
        raise FileError("That file doesn't exist")
    ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        try:
            text = "\n\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages[:40])
        except Exception as e:
            raise FileError(f"Couldn't read the PDF ({type(e).__name__})")
    elif ext in (".docx", ".doc", ".pages", ".odt"):
        import subprocess
        try:
            text = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdout", str(p)], capture_output=True,
                                  timeout=30, text=True).stdout
        except (OSError, subprocess.TimeoutExpired):
            raise FileError("Couldn't convert that document to text")
    else:
        with open(p, "rb") as f:
            raw = f.read(MAX_READ)
        if b"\0" in raw[:4096] and ext not in TEXT_EXT:
            raise FileError("That's a binary file; the agent can only read text, PDFs and documents")
        text = raw.decode("utf-8", errors="replace")
    return {"path": display(p), "chars": len(text), "text": text[:MAX_TEXT],
            **({"truncated": True} if len(text) > MAX_TEXT else {})}


def search_files(s: AgentSettings, query: str, folder: str | None = None, content: bool = True,
                 limit: int = 30) -> dict:
    roots = [resolve(s, folder)] if folder else [r for r, m in _rules(s) if m != "restricted"]
    q = query.lower().strip()
    if not q:
        raise FileError("Give something to search for")
    pattern = q if any(c in q for c in "*?[") else None
    hits, scanned, started = [], 0, time.monotonic()
    restricted = [r for r, m in _rules(s) if m == "restricted"]
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            d = Path(dirpath)
            dirnames[:] = [x for x in dirnames if not x.startswith(".") and not any(
                (d / x) == r or r in (d / x).parents for r in restricted)]
            for name in filenames:
                if name.startswith("."):
                    continue
                scanned += 1
                if scanned > 5000 or time.monotonic() - started > 8:
                    return {"results": hits, "note": "Stopped early (too many files); narrow the folder"}
                fp = d / name
                match = fnmatch.fnmatch(name.lower(), pattern) if pattern else q in name.lower()
                line = None
                if not match and content and not pattern and fp.suffix.lower() in TEXT_EXT:
                    try:
                        if fp.stat().st_size < 1_000_000:
                            for ln in fp.read_text(errors="ignore").splitlines():
                                if q in ln.lower():
                                    match, line = True, ln.strip()[:200]
                                    break
                    except OSError:
                        pass
                if match:
                    hits.append({"path": display(fp), **({"line": line} if line else {})})
                    if len(hits) >= limit:
                        return {"results": hits}
    return {"results": hits}


# ---------------------------------------------------------------- writing

def _backup(p: Path) -> str | None:
    """Keep the previous version of a file the agent is about to change."""
    if not p.is_file():
        return None
    hist = workspace() / ".history"
    hist.mkdir(parents=True, exist_ok=True)
    dest = hist / f"{datetime.now():%Y%m%d-%H%M%S}-{p.name}"
    shutil.copy2(p, dest)
    return display(dest)


def write_file(s: AgentSettings, path: str, content: str, mode: str = "create") -> dict:
    """mode: create (fails if it exists) | overwrite | append."""
    if len(content.encode()) > MAX_WRITE:
        raise FileError("That's too much text for one file write")
    p = resolve(s, path, "write")
    if p.is_dir():
        raise FileError("That's a folder")
    if not p.parent.exists():
        resolve(s, str(p.parent), "write")
        p.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if p.exists():
        if mode == "create":
            raise FileError("That file already exists; use mode overwrite or append (the old version is kept)")
        backup = _backup(p)
    with open(p, "a" if mode == "append" else "w", encoding="utf-8") as f:
        f.write(content)
    return {"path": display(p), "bytes": p.stat().st_size, **({"previous_version": backup} if backup else {})}


def make_folder(s: AgentSettings, path: str) -> dict:
    p = resolve(s, path, "write")
    p.mkdir(parents=True, exist_ok=True)
    return {"folder": display(p)}


def move(s: AgentSettings, source: str, destination: str) -> dict:
    src = resolve(s, source, "write")
    dst = resolve(s, destination, "write")
    if not src.exists():
        raise FileError("The source doesn't exist")
    if dst.is_dir():
        dst = dst / src.name
        resolve(s, str(dst), "write")
    if dst.exists():
        raise FileError("Something with that name already exists there (nothing was overwritten)")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    return {"moved": display(src), "to": display(dst)}


def trash(s: AgentSettings, path: str) -> dict:
    """Move to the user's Trash (recoverable). Never deletes permanently."""
    p = resolve(s, path, "write")
    if not p.exists():
        raise FileError("That doesn't exist")
    if any(p == r for r, _ in _rules(s)):
        raise FileError("The agent can't trash a whole allowed folder")
    bin_ = Path.home() / ".Trash"
    bin_.mkdir(exist_ok=True)
    dest = bin_ / p.name
    if dest.exists():
        dest = bin_ / f"{p.stem} {datetime.now():%H.%M.%S}{p.suffix}"
    shutil.move(str(p), str(dest))
    return {"moved_to_trash": display(p)}
