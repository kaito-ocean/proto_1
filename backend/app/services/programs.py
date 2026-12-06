"""Approved programs: the only things the assistant can start. Fixed path and arguments, never a shell,
never arguments from the model. Managed only from the Mac app (local API); run only by the owner after Confirm."""

import asyncio
import os
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ApprovedProgram, utcnow
from app.services.common import Invalid, NotFound

NAME_RE = re.compile(r"^[\w .+-]{1,40}$")
TIMEOUT = 60


def validate(name: str, path: str, args: list[str]) -> tuple[str, str, list[str]]:
    name = name.strip()
    if not NAME_RE.match(name):
        raise Invalid("Name: 1–40 letters, numbers, spaces, . + - or _")
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise Invalid("Use the program's full path")
    if p.suffix == ".app":
        if not p.is_dir():
            raise Invalid("That app doesn't exist")
    elif p.suffix == ".py":
        if not p.is_file():
            raise Invalid("That Python script doesn't exist")
    elif not (p.is_file() and os.access(p, os.X_OK)):
        raise Invalid("That file doesn't exist or isn't a program")
    if len(args) > 10 or any(len(a) > 200 or "\0" in a for a in args):
        raise Invalid("At most 10 arguments of up to 200 characters")
    return name, str(p), list(args)


def add(db: Session, name: str, path: str, args: list[str] | None = None, description: str | None = None) -> ApprovedProgram:
    name, path, args = validate(name, path, args or [])
    if db.scalar(select(ApprovedProgram).where(ApprovedProgram.name == name)):
        raise Invalid(f"There is already a program called “{name}”")
    prog = ApprovedProgram(name=name, path=path, args=args, description=(description or "")[:300] or None)
    db.add(prog)
    db.commit()
    return prog


def find(db: Session, name: str) -> ApprovedProgram:
    prog = db.scalar(select(ApprovedProgram).where(ApprovedProgram.name.ilike(name.strip())))
    if prog is None:
        names = ", ".join(p.name for p in db.scalars(select(ApprovedProgram))) or "none yet"
        raise NotFound(f"“{name}” isn't an approved program. Approved programs: {names}. "
                       "The owner can add programs in proto_1 Settings → Programs.")
    return prog


def command(prog: ApprovedProgram) -> list[str]:
    if prog.path.endswith(".app"):
        return ["/usr/bin/open", "-a", prog.path, *(["--args", *prog.args] if prog.args else [])]
    if prog.path.endswith(".py"):  # approved Python script: run with the system Python, never through a shell
        return ["/usr/bin/python3", prog.path, *prog.args]
    return [prog.path, *prog.args]


async def run(db: Session, prog: ApprovedProgram) -> dict:
    validate(prog.name, prog.path, prog.args)  # still there and still a program?
    proc = await asyncio.create_subprocess_exec(*command(prog), stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), TIMEOUT)
        code = proc.returncode
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        out, code = b"", None
    prog.last_run_at = utcnow()
    db.commit()
    text = out.decode(errors="replace").strip()
    return {"program": prog.name, "exit_code": code, "timed_out": code is None,
            "output": text[-2000:] if text else ""}
