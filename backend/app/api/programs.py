"""Approved programs (local Mac-app API only: nobody can change this list from Telegram)."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.db.models import ApprovedProgram
from app.security import rbac
from app.security.rbac import Principal
from app.services import programs
from app.services.common import NotFound

router = APIRouter(prefix="/programs", tags=["programs"])


class ProgramIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    path: str = Field(min_length=1, max_length=1000)
    args: list[str] = Field(default_factory=list, max_length=10)
    description: str | None = Field(default=None, max_length=300)


def _out(p: ApprovedProgram) -> dict:
    return {"id": p.id, "name": p.name, "path": p.path, "args": p.args, "description": p.description,
            "last_run_at": p.last_run_at}


@router.get("")
def list_programs(db: Session = Depends(get_db)):
    return [_out(p) for p in db.scalars(select(ApprovedProgram).order_by(ApprovedProgram.name))]


@router.post("", status_code=201)
def add_program(data: ProgramIn, db: Session = Depends(get_db)):
    p = programs.add(db, data.name, data.path, data.args, data.description)
    rbac.log_access(db, Principal.local_owner(), f"admin:add_program:{p.name}", True, "owner (Mac app)",
                    rbac.Perm.OWNER_ADMIN)
    return _out(p)


@router.delete("/{program_id}", status_code=204)
def remove_program(program_id: int, db: Session = Depends(get_db)):
    p = db.get(ApprovedProgram, program_id)
    if p is None:
        raise NotFound("Program not found")
    rbac.log_access(db, Principal.local_owner(), f"admin:remove_program:{p.name}", True, "owner (Mac app)",
                    rbac.Perm.OWNER_ADMIN)
    db.delete(p)
    db.commit()
