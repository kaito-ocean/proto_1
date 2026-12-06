"""Video library (watch later): YouTube links saved from chat, Telegram or the app, sorted into topics by the local AI.

- Only YouTube is supported. Metadata comes from YouTube's public oEmbed endpoint (title, channel, thumbnail; no
  key), plus the description when a YouTube Data API key is set for the agent. Nothing is downloaded except one small
  thumbnail image, kept in the data folder so the library works offline and after a video disappears.
- Topics are two levels (Topic → Subtopic). The local model (Ollama) picks from existing ones or creates new ones;
  if the AI is unavailable the video goes to "Other" and can be sorted later (or by hand).
- The stored URL is always exactly what the user sent. Duplicates are detected by the YouTube video id.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import SavedVideo, VideoCategory, utcnow

log = logging.getLogger(__name__)

THUMB_DIR: Path | None = None             # set at startup (data folder / "videos")
TRANSPORT: httpx.AsyncBaseTransport | None = None   # tests inject a fake network
UA = "proto_1/3.4 (personal video library; httpx)"

SEED = ["Technology", "Artificial Intelligence", "Programming", "Finance & Business", "Productivity", "Education",
        "Science", "History", "Philosophy", "Psychology", "Fashion & Style", "Fitness", "Music", "Gaming", "Travel",
        "Entertainment", "Other"]
OTHER = "Other"


class VideoError(Exception):
    """A clear, user-facing reason a video couldn't be saved."""


# ---------------------------------------------------------------- links

URL_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YT_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be",
             "youtube-nocookie.com", "www.youtube-nocookie.com"}


def find_urls(text: str) -> list[str]:
    return [u.rstrip(".,;:!?") for u in URL_RE.findall(text or "")]


def youtube_id(url: str) -> str | None:
    """The 11-character video id, or None if this isn't a YouTube video link."""
    try:
        u = urlparse(url.strip())
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host not in _YT_HOSTS:
        return None
    parts = [p for p in u.path.split("/") if p]
    vid = None
    if host.endswith("youtu.be"):
        vid = parts[0] if parts else None
    elif parts and parts[0] == "watch":
        vid = (parse_qs(u.query).get("v") or [None])[0]
    elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v", "e"):
        vid = parts[1]
    return vid if vid and _YT_ID.match(vid) else None


def is_youtube(url: str) -> bool:
    return youtube_id(url) is not None


# ---------------------------------------------------------------- intent (chat / Telegram)

_SAVE = re.compile(
    r"\b(save|add|put|keep|store|bookmark|stash|queue)\b[^.?!]{0,60}\b(video|vid|clip|youtube|watch ?later|watch-later|"
    r"watch ?list|library|for later|to watch)\b"
    r"|\b(want|wanna|going|gonna|need|have|plan|planning|like|would like|'d like)\b[^.?!]{0,15}\bto watch\b[^.?!]{0,20}\blater\b"
    r"|\bwatch ?later\b|\bwatch-later\b|\bto my (watch ?list|video library|library|videos)\b", re.I)
_NEGATED = re.compile(r"\b(don'?t|do not|never|no need to)\s+(save|add|put|keep)\b", re.I)
_UNDO = re.compile(r"^\s*(undo( that| it)?|remove (it|that)( video)?|don'?t save (it|that)|take (it|that) out|"
                   r"delete (it|that)( video)?)\s*[.!]*\s*$", re.I)


def wants_to_save(text: str) -> bool:
    """True only when the message clearly asks to save a video (a bare link is not enough)."""
    t = text or ""
    return bool(_SAVE.search(t)) and not _NEGATED.search(t)


def wants_undo(text: str) -> bool:
    return bool(_UNDO.match(text or ""))


# ---------------------------------------------------------------- metadata

@dataclass
class Meta:
    title: str | None = None
    channel: str | None = None
    channel_url: str | None = None
    thumbnail_url: str | None = None
    description: str | None = None
    status: str = "ok"       # ok | unavailable | private


async def fetch_metadata(url: str, vid: str) -> Meta:
    """Public metadata from oEmbed; never raises (missing pieces stay None)."""
    m = Meta(thumbnail_url=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg")
    try:
        async with httpx.AsyncClient(transport=TRANSPORT, timeout=12, headers={"User-Agent": UA}) as c:
            r = await c.get("https://www.youtube.com/oembed",
                            params={"url": f"https://www.youtube.com/watch?v={vid}", "format": "json"})
            if r.status_code == 200:
                d = r.json()
                m.title = (d.get("title") or "").strip() or None
                m.channel = (d.get("author_name") or "").strip() or None
                m.channel_url = d.get("author_url")
                m.thumbnail_url = d.get("thumbnail_url") or m.thumbnail_url
            elif r.status_code in (401, 403):
                m.status = "private"
            elif r.status_code in (400, 404):
                m.status = "unavailable"
            else:
                m.status = "unavailable"
            from app.agent import web  # YouTube Data API key, if the user added one (Settings → Agent)
            if m.status == "ok" and web._youtube_key:
                r2 = await c.get("https://www.googleapis.com/youtube/v3/videos",
                                 params={"part": "snippet", "id": vid, "key": web._youtube_key})
                if r2.status_code == 200 and r2.json().get("items"):
                    m.description = (r2.json()["items"][0]["snippet"].get("description") or "")[:2000] or None
    except (httpx.HTTPError, ValueError) as e:
        log.info("Video metadata unavailable: %s", type(e).__name__)
        m.status = "unavailable"
    return m


async def save_thumbnail(vid: str, url: str | None) -> str | None:
    """Keep one small widescreen thumbnail (YouTube's standard one has black bars, so the 16:9 versions come first)."""
    if THUMB_DIR is None:
        return None
    candidates = [f"https://i.ytimg.com/vi/{vid}/hq720.jpg", f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"]
    if url:
        candidates.append(url)
    try:
        THUMB_DIR.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(transport=TRANSPORT, timeout=12, headers={"User-Agent": UA}) as c:
            for u in candidates:
                r = await c.get(u)
                if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/") \
                        and 1000 < len(r.content) <= 2_000_000:
                    name = f"{vid}.jpg"
                    (THUMB_DIR / name).write_bytes(r.content)
                    return name
        return None
    except (httpx.HTTPError, OSError) as e:
        log.info("Thumbnail not saved: %s", type(e).__name__)
        return None


async def refresh(db: Session, v: SavedVideo) -> SavedVideo:
    """Read the video's details and thumbnail again (e.g. it was offline when saved, or it changed)."""
    vid = youtube_id(v.url)
    if vid is None:
        raise VideoError("Only YouTube videos can be refreshed")
    meta = await fetch_metadata(v.url, vid)
    v.metadata_status = meta.status
    if meta.status == "ok":
        v.title = meta.title or v.title
        v.channel, v.channel_url = meta.channel or v.channel, meta.channel_url or v.channel_url
        v.description = meta.description or v.description
        v.thumbnail_url = meta.thumbnail_url
        v.thumbnail_file = await save_thumbnail(vid, meta.thumbnail_url) or v.thumbnail_file
    db.commit()
    db.refresh(v)
    return v


# ---------------------------------------------------------------- categories

def ensure_seed(db: Session) -> None:
    if db.scalar(select(func.count(VideoCategory.id))):
        return
    for name in SEED:
        db.add(VideoCategory(name=name, parent_id=None, created_by="seed"))
    db.commit()


def topic(db: Session, name: str, by: str = "ai") -> VideoCategory:
    name = " ".join(name.split())[:80] or OTHER
    c = db.scalar(select(VideoCategory).where(VideoCategory.parent_id.is_(None),
                                              func.lower(VideoCategory.name) == name.lower()))
    if c is None:
        c = VideoCategory(name=name, parent_id=None, created_by=by)
        db.add(c)
        db.flush()
    return c


def subtopic(db: Session, parent: VideoCategory, name: str | None, by: str = "ai") -> VideoCategory:
    if not name or not name.strip() or name.strip().lower() == parent.name.lower():
        return parent
    name = " ".join(name.split())[:80]
    c = db.scalar(select(VideoCategory).where(VideoCategory.parent_id == parent.id,
                                              func.lower(VideoCategory.name) == name.lower()))
    if c is None:
        c = VideoCategory(name=name, parent_id=parent.id, created_by=by)
        db.add(c)
        db.flush()
    return c


def path(db: Session, cat: VideoCategory | None) -> tuple[str, str | None]:
    """(topic, subtopic)"""
    if cat is None:
        return OTHER, None
    if cat.parent_id:
        parent = db.get(VideoCategory, cat.parent_id)
        return (parent.name if parent else OTHER), cat.name
    return cat.name, None


def label(db: Session, cat: VideoCategory | None) -> str:
    t, s = path(db, cat)
    return f"{t} → {s}" if s else t


def tree(db: Session) -> str:
    """Existing topics for the model: 'Technology (AI, Gadgets); History; …'"""
    tops = list(db.scalars(select(VideoCategory).where(VideoCategory.parent_id.is_(None)).order_by(VideoCategory.name)))
    out = []
    for t in tops:
        subs = [s.name for s in db.scalars(select(VideoCategory).where(VideoCategory.parent_id == t.id)
                                          .order_by(VideoCategory.name))]
        out.append(t.name + (f" ({', '.join(subs)})" if subs else ""))
    return "; ".join(out)


CLASSIFY_PROMPT = (
    "You sort videos into a personal library. Decide the topic mainly from the TITLE (use the channel and description "
    "only to break ties). Prefer an existing topic and subtopic; create a new subtopic when it helps (e.g. History → "
    "Roman Empire, Technology → AI) and a new topic only if none fits. Keep names short (1-3 words, Title Case). "
    'Reply with JSON only: {"topic": "...", "subtopic": "..." or null}')


async def classify(db: Session, llm, opts, title: str, channel: str | None, description: str | None) -> tuple[VideoCategory, str]:
    """(category, 'ai' | 'fallback'). Never raises: if the AI can't answer, the video goes to Other."""
    facts = f"Existing topics: {tree(db)}\nTitle: {title}\nChannel: {channel or 'unknown'}\n" \
            f"Description: {(description or 'none')[:500]}"
    if llm is not None and opts is not None:
        try:
            parts: list[str] = []

            async def run():
                async for ch in llm.stream_chat([{"role": "system", "content": CLASSIFY_PROMPT},
                                                 {"role": "user", "content": facts}], opts):
                    if ch.content:
                        parts.append(ch.content)
            await asyncio.wait_for(run(), 90)
            text = "".join(parts)
            m = re.search(r"\{.*\}", text, re.S)
            data = json.loads(m.group(0)) if m else {}
            t = str(data.get("topic") or "").strip()
            if t:
                top = topic(db, t)
                sub = subtopic(db, top, data.get("subtopic") if isinstance(data.get("subtopic"), str) else None)
                return sub, "ai"
        except Exception as e:  # LLMError, timeout, bad JSON
            log.info("Video classification fell back to Other: %s", type(e).__name__)
    return topic(db, OTHER, by="seed"), "fallback"


# ---------------------------------------------------------------- saving

@dataclass
class SaveResult:
    video: SavedVideo
    created: bool
    label: str
    note: str | None = None   # e.g. metadata unavailable / AI unavailable


async def save(db: Session, url: str, *, llm=None, opts=None, via: str = "app", hint: str | None = None) -> SaveResult:
    """Save a YouTube video (or report the existing copy). `hint` is the user's message, used as the title when the
    video's own title can't be fetched."""
    ensure_seed(db)
    url = url.strip()
    vid = youtube_id(url)
    if vid is None:
        if not url.lower().startswith(("http://", "https://")):
            raise VideoError("That doesn't look like a link. Send the full YouTube address (https://…).")
        raise VideoError("Only YouTube videos can be saved for now.")
    key = f"youtube:{vid}"
    existing = db.scalar(select(SavedVideo).where(SavedVideo.video_key == key))
    if existing:
        return SaveResult(existing, False, label(db, db.get(VideoCategory, existing.category_id) if existing.category_id else None))
    meta = await fetch_metadata(url, vid)
    notes = []
    title = meta.title
    if not title:
        cleaned = " ".join(URL_RE.sub("", hint or "").split())
        cleaned = re.sub(r"(?i)\b(please|save|add|put|this|that|video|to|my|for|later|watch ?later|watchlist|library|"
                         r"youtube|i want to watch|it|in|the)\b[:,]?", " ", cleaned)
        cleaned = " ".join(cleaned.split())
        title = cleaned if len(cleaned) >= 4 else f"YouTube video {vid}"
        notes.append({"private": "The video is private or restricted, so its details couldn't be read.",
                      "unavailable": "YouTube didn't return the video's details (it may be deleted, or you're offline)."}
                     .get(meta.status, "The video's details couldn't be read."))
    cat, how = await classify(db, llm, opts, title, meta.channel, meta.description)
    if how == "fallback":
        notes.append("The AI couldn't sort it right now, so it's in Other — change the topic in Video, or press "
                     "Sort with AI later.")
    thumb = await save_thumbnail(vid, meta.thumbnail_url) if meta.status == "ok" else None
    v = SavedVideo(url=url, platform="youtube", video_key=key, title=title[:500], channel=meta.channel,
                   channel_url=meta.channel_url, description=meta.description, thumbnail_url=meta.thumbnail_url,
                   thumbnail_file=thumb, metadata_status=meta.status, category_id=cat.id, classified_by=how,
                   added_via=via)
    db.add(v)
    db.commit()
    db.refresh(v)
    return SaveResult(v, True, label(db, cat), " ".join(notes) or None)


async def reclassify(db: Session, v: SavedVideo, llm, opts) -> str:
    cat, how = await classify(db, llm, opts, v.title, v.channel, v.description)
    v.category_id, v.classified_by = cat.id, how
    db.commit()
    return label(db, cat)


def set_category(db: Session, v: SavedVideo, topic_name: str, sub_name: str | None) -> str:
    top = topic(db, topic_name, by="user")
    cat = subtopic(db, top, sub_name, by="user")
    v.category_id, v.classified_by = cat.id, "user"
    db.commit()
    return label(db, cat)


def remove(db: Session, v: SavedVideo) -> None:
    if v.thumbnail_file and THUMB_DIR is not None:
        try:
            (THUMB_DIR / v.thumbnail_file).unlink(missing_ok=True)
        except OSError:
            pass
    db.delete(v)
    db.commit()


def plain(text: str) -> str:
    """The reply without Markdown, for places that show plain text (banners)."""
    return text.replace("**", "").split("\n\n_(")[0]


def reply_for(r: SaveResult) -> str:
    v = r.video
    if not r.created:
        return f"That video is already in your Video library under **{r.label}**: “{v.title}”."
    out = f"Saved to your Video library under **{r.label}**: “{v.title}”" + (f" by {v.channel}" if v.channel else "") + "."
    if r.note:
        out += f"\n\n{r.note}"
    out += "\n\n_(Say “undo” if you didn't mean to save it.)_"
    return out
