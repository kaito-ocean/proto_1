"""Data & Storage (local Mac-app API only): storage info, export, backups and restore."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services import backup as bk

router = APIRouter(prefix="/data", tags=["data"])


def _cfg(request: Request):
    return request.app.state.config


@router.get("/info")
def info(request: Request, db: Session = Depends(get_db)):
    c = _cfg(request)
    return bk.info(db, c.data_dir, c.db_path)


@router.get("/export")
def export(db: Session = Depends(get_db)):
    return Response(bk.export(db), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="proto_1-export.json"'})


@router.post("/backup")
def make_backup(request: Request, db: Session = Depends(get_db)):
    db.commit()
    c = _cfg(request)
    p = bk.backup(c.db_path, c.data_dir)
    return {"name": p.name, "bytes": p.stat().st_size}


@router.get("/backups/{name}")
def download_backup(name: str, request: Request):
    d = bk.backups_dir(_cfg(request).data_dir)
    p = (d / name).resolve()
    if p.parent != d.resolve() or not p.is_file() or p.suffix != ".db":
        raise HTTPException(404, "No such backup")
    return Response(p.read_bytes(), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{p.name}"'})


@router.post("/restore")
async def restore(request: Request):
    data = await request.body()
    if not data:
        raise HTTPException(422, "Empty file")
    try:
        counts = bk.stage_restore(data, _cfg(request).data_dir)
    except bk.RestoreError as e:
        raise HTTPException(422, str(e))
    return {"staged": True, "counts": counts,
            "message": "Quit and reopen proto_1 to finish restoring. Your current data is kept as a backup."}


@router.delete("/restore")
def cancel_restore(request: Request):
    bk.cancel_restore(_cfg(request).data_dir)
    return {"staged": False}
