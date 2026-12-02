"""Video library API for the Mac app."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import SavedVideo, VideoCategory, utcnow
from app.db.session import get_db
from app.services import settings as settings_svc
from app.services import videos as svc
from app.services.llm.base import ModelOptions

router = APIRouter(prefix="/videos", tags=["videos"])


def _opts(request: Request, db: Session) -> ModelOptions:
    ai = settings_svc.get_ai(db, request.app.state.config)
    return ModelOptions(model=ai.model, base_url=ai.ollama_url, temperature=0.2, max_tokens=120,
                        context_length=ai.context_length, think=False)


def out(db: Session, v: SavedVideo) -> dict:
    cat = db.get(VideoCategory, v.category_id) if v.category_id else None
    t, s = svc.path(db, cat)
    return {"id": v.id, "url": v.url, "platform": v.platform, "title": v.title, "channel": v.channel,
            "channel_url": v.channel_url, "description": v.description, "has_thumbnail": bool(v.thumbnail_file),
            "metadata_status": v.metadata_status, "category_id": v.category_id, "topic": t, "subtopic": s,
            "classified_by": v.classified_by, "watched": v.watched, "watched_at": v.watched_at,
            "added_at": v.created_at, "added_via": v.added_via}


def _get(db: Session, vid: int) -> SavedVideo:
    v = db.get(SavedVideo, vid)
    if v is None:
        raise HTTPException(404, "Video not found")
    return v


@router.get("")
def list_videos(q: str = "", topic_id: int | None = None, category_id: int | None = None,
                watched: bool | None = None, limit: int = 500, db: Session = Depends(get_db)):
    svc.ensure_seed(db)
    stmt = select(SavedVideo)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(SavedVideo.title.ilike(like), SavedVideo.channel.ilike(like)))
    if category_id:
        stmt = stmt.where(SavedVideo.category_id == category_id)
    elif topic_id:
        subs = list(db.scalars(select(VideoCategory.id).where(VideoCategory.parent_id == topic_id)))
        stmt = stmt.where(SavedVideo.category_id.in_([topic_id, *subs]))
    if watched is not None:
        stmt = stmt.where(SavedVideo.watched.is_(watched))
    return [out(db, v) for v in db.scalars(stmt.order_by(SavedVideo.created_at.desc()).limit(min(limit, 2000)))]


@router.get("/categories")
def categories(db: Session = Depends(get_db)):
    """Topics with their subtopics and how many videos each has (topics count their subtopics' videos too)."""
    svc.ensure_seed(db)
    counts = dict(db.execute(select(SavedVideo.category_id, func.count()).group_by(SavedVideo.category_id)).all())
    unwatched = dict(db.execute(select(SavedVideo.category_id, func.count()).where(SavedVideo.watched.is_(False))
                                .group_by(SavedVideo.category_id)).all())
    tops = list(db.scalars(select(VideoCategory).where(VideoCategory.parent_id.is_(None)).order_by(VideoCategory.name)))
    result = []
    for t in tops:
        subs = list(db.scalars(select(VideoCategory).where(VideoCategory.parent_id == t.id).order_by(VideoCategory.name)))
        total = counts.get(t.id, 0) + sum(counts.get(s.id, 0) for s in subs)
        result.append({"id": t.id, "name": t.name, "created_by": t.created_by, "count": total,
                       "unwatched": unwatched.get(t.id, 0) + sum(unwatched.get(s.id, 0) for s in subs),
                       "subtopics": [{"id": s.id, "name": s.name, "created_by": s.created_by,
                                      "count": counts.get(s.id, 0)} for s in subs]})
    # Topics with videos first, then the empty starting topics (alphabetical within each), Other last.
    result.sort(key=lambda c: (c["name"] == svc.OTHER, c["count"] == 0, c["name"]))
    return result


class SaveIn(BaseModel):
    url: str = Field(min_length=4, max_length=2000)


@router.post("", status_code=201)
async def save_video(body: SaveIn, request: Request, response: Response, db: Session = Depends(get_db)):
    try:
        r = await svc.save(db, body.url, llm=request.app.state.llm, opts=_opts(request, db), via="app")
    except svc.VideoError as e:
        raise HTTPException(422, str(e))
    if not r.created:
        response.status_code = 200
    return {"video": out(db, r.video), "created": r.created, "label": r.label, "note": r.note,
            "message": svc.plain(svc.reply_for(r))}


class VideoPatch(BaseModel):
    watched: bool | None = None
    topic: str | None = Field(default=None, min_length=1, max_length=80)
    subtopic: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, min_length=1, max_length=500)


@router.patch("/{video_id}")
def patch_video(video_id: int, body: VideoPatch, db: Session = Depends(get_db)):
    v = _get(db, video_id)
    data = body.model_dump(exclude_unset=True)
    if "watched" in data:
        v.watched = bool(body.watched)
        v.watched_at = utcnow() if v.watched else None
    if body.title:
        v.title = body.title.strip()
    if body.topic:
        svc.set_category(db, v, body.topic, body.subtopic)
    db.commit()
    return out(db, v)


@router.post("/{video_id}/classify")
async def classify_video(video_id: int, request: Request, db: Session = Depends(get_db)):
    v = _get(db, video_id)
    label = await svc.reclassify(db, v, request.app.state.llm, _opts(request, db))
    if v.classified_by == "fallback":
        raise HTTPException(503, "The AI couldn't sort it right now (is it running?). It stays in Other.")
    return {**out(db, v), "label": label}


@router.post("/{video_id}/refresh")
async def refresh_video(video_id: int, db: Session = Depends(get_db)):
    try:
        v = await svc.refresh(db, _get(db, video_id))
    except svc.VideoError as e:
        raise HTTPException(422, str(e))
    return out(db, v)


@router.delete("/{video_id}", status_code=204)
def delete_video(video_id: int, db: Session = Depends(get_db)):
    svc.remove(db, _get(db, video_id))
    return Response(status_code=204)


@router.get("/{video_id}/thumbnail")
def thumbnail(video_id: int, db: Session = Depends(get_db)):
    v = _get(db, video_id)
    if not v.thumbnail_file or svc.THUMB_DIR is None or not (svc.THUMB_DIR / v.thumbnail_file).is_file():
        raise HTTPException(404, "No thumbnail")
    return FileResponse(svc.THUMB_DIR / v.thumbnail_file, media_type="image/jpeg")


class CategoryPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    merge_into: int | None = None


@router.patch("/categories/{category_id}")
def edit_category(category_id: int, body: CategoryPatch, db: Session = Depends(get_db)):
    c = db.get(VideoCategory, category_id)
    if c is None:
        raise HTTPException(404, "Topic not found")
    if body.merge_into:
        target = db.get(VideoCategory, body.merge_into)
        if target is None or target.id == c.id:
            raise HTTPException(422, "Pick another topic to merge into")
        ids = [c.id, *db.scalars(select(VideoCategory.id).where(VideoCategory.parent_id == c.id))]
        for v in db.scalars(select(SavedVideo).where(SavedVideo.category_id.in_(ids))):
            v.category_id = target.id
        db.delete(c)
        db.commit()
        return {"merged_into": target.id}
    if body.name:
        clash = db.scalar(select(VideoCategory).where(VideoCategory.parent_id == c.parent_id if c.parent_id else
                                                      VideoCategory.parent_id.is_(None),
                                                      func.lower(VideoCategory.name) == body.name.strip().lower(),
                                                      VideoCategory.id != c.id))
        if clash:
            raise HTTPException(422, "A topic with that name already exists — merge them instead")
        c.name = " ".join(body.name.split())
        db.commit()
    return {"id": c.id, "name": c.name}


@router.delete("/categories/{category_id}", status_code=204)
def delete_category(category_id: int, db: Session = Depends(get_db)):
    """Videos in it (and its subtopics) move to Other; nothing is deleted from the library."""
    c = db.get(VideoCategory, category_id)
    if c is None:
        raise HTTPException(404, "Topic not found")
    if c.parent_id is None and c.name == svc.OTHER:
        raise HTTPException(422, "Other can't be deleted")
    other = svc.topic(db, svc.OTHER, by="seed")
    ids = [c.id, *db.scalars(select(VideoCategory.id).where(VideoCategory.parent_id == c.id))]
    for v in db.scalars(select(SavedVideo).where(SavedVideo.category_id.in_(ids))):
        v.category_id, v.classified_by = other.id, "user"
    db.delete(c)
    db.commit()
    return Response(status_code=204)
