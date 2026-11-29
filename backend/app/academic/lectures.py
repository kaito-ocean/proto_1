"""Lecture recordings → timestamped transcripts → summaries and study materials. All local (faster-whisper).

- Audio is stored once per content (same recording twice = one lecture). Formats: anything FFmpeg/PyAV decodes
  (MP3, WAV, M4A, AAC, OGG/Opus voice notes, MP4/MOV audio tracks, FLAC…).
- Transcription runs as a background job in 10-minute windows; after each window the segments and the resume point
  are saved, so a quit or crash continues where it stopped.
- The transcript becomes a searchable document whose passages cite their time ("Lecture 4, 12:34").
- The summary uses only what was said: overview, concepts, definitions, formulas, examples, the professor's
  remarks (with times), possible exam topics, and unclear/inaudible parts. Speaker separation isn't done (not
  reliable without a separate diarization model).
- Only record lectures you're allowed to record.
"""

from __future__ import annotations

import gc
import hashlib
import logging
import os
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academic import jobs
from app.db.models import AcademicDocument, DocumentChunk, Lecture, TranscriptSegment, utcnow
from app.db.session import SessionLocal

log = logging.getLogger(__name__)
WINDOW_S = 600
SAMPLE_RATE = 16000
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".mp4", ".mov", ".m4v", ".webm",
             ".aiff", ".aif", ".caf", ".wma", ".amr"}


class LectureError(Exception):
    final = True


def models_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "sudoAI" / "models" / "whisper"


def fmt_time(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def add_lecture(db: Session, data: bytes, filename: str, *, course_id: int | None = None, title: str | None = None,
                recorded_on: date | None = None) -> tuple[Lecture, bool]:
    from app.academic.documents import data_dir
    ext = Path(filename).suffix.lower()
    if ext and ext not in AUDIO_EXT:
        raise LectureError(f"Unsupported audio type {ext}.")
    sha = hashlib.sha256(data).hexdigest()
    existing = db.scalar(select(Lecture).where(Lecture.sha256 == sha))
    if existing:
        return existing, False
    folder = data_dir() / "lectures"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{sha}{ext or '.audio'}"
    path.write_bytes(data)
    os.chmod(path, 0o600)
    lec = Lecture(course_id=course_id, title=(title or Path(filename).stem or "Lecture")[:300],
                  recorded_on=recorded_on or utcnow().date(), audio_path=str(path), sha256=sha)
    db.add(lec)
    db.commit()
    jobs.enqueue(db, "transcribe", lec.id)
    return lec, True


# ---------- speech-to-text engine (replaceable in tests) ----------

class WhisperEngine:
    """faster-whisper, loaded only while a job runs (frees memory afterwards)."""

    def __init__(self, model: str, device: str):
        from faster_whisper import WhisperModel
        dev = "auto" if device == "auto" else device
        self.model = WhisperModel(model, device=dev, compute_type="int8", download_root=str(models_dir()))

    def load_audio(self, path: str):
        from faster_whisper import decode_audio
        return decode_audio(path, sampling_rate=SAMPLE_RATE)

    def transcribe(self, audio) -> list[tuple[float, float, str]]:
        segments, _info = self.model.transcribe(audio, vad_filter=True, beam_size=5,
                                                condition_on_previous_text=False)
        return [(s.start, s.end, s.text.strip()) for s in segments if s.text.strip()]

    def close(self) -> None:
        del self.model
        gc.collect()


def make_engine(model: str, device: str):
    """Hook for tests (they replace this)."""
    return WhisperEngine(model, device)


def _transcribe_sync(job_id: int, lecture_id: int) -> str:
    from app.academic import settings as acad
    with SessionLocal() as db:
        lec = db.get(Lecture, lecture_id)
        if lec is None:
            return "lecture deleted"
        s = acad.get(db)
        lec.status, lec.error = "transcribing", None
        db.commit()
        path, start_at = lec.audio_path, lec.done_until_s
    try:
        engine = make_engine(s.whisper_model, s.whisper_device)
    except ImportError as e:
        raise LectureError("Speech-to-text (faster-whisper) isn't installed.") from e
    try:
        try:
            audio = engine.load_audio(path)
        except Exception as e:
            raise LectureError("This recording couldn't be decoded. Is it a damaged or protected file?") from e
        duration = len(audio) / SAMPLE_RATE
        with SessionLocal() as db:
            db.get(Lecture, lecture_id).duration_s = duration
            db.commit()
        t = start_at
        while t < duration:
            end = min(duration, t + WINDOW_S)
            piece = audio[int(t * SAMPLE_RATE):int(end * SAMPLE_RATE)]
            segs = engine.transcribe(piece)
            with SessionLocal() as db:
                for a, b, text in segs:
                    db.add(TranscriptSegment(lecture_id=lecture_id, start_s=round(t + a, 2), end_s=round(t + b, 2),
                                             text=text))
                lec = db.get(Lecture, lecture_id)
                lec.done_until_s, lec.progress = end, round(end / duration * 0.85, 3)  # summary = last 15%
                db.commit()
            jobs.progress(job_id, end / duration * 0.85, f"transcribed {fmt_time(end)} of {fmt_time(duration)}")
            t = end
    finally:
        try:
            engine.close()
        except Exception:
            pass
    return f"{fmt_time(duration)} transcribed"


def build_transcript_document(db: Session, lec: Lecture) -> AcademicDocument:
    """The transcript as a searchable document whose passages remember their start time."""
    segs = list(lec.segments)
    text = "\n".join(f"[{fmt_time(s.start_s)}] {s.text}" for s in segs)
    sha = hashlib.sha256(f"lecture:{lec.id}:{text}".encode()).hexdigest()
    doc = db.get(AcademicDocument, lec.document_id) if lec.document_id else None
    if doc is None:
        doc = AcademicDocument(course_id=lec.course_id, title=f"Lecture: {lec.title}", filename=f"{lec.title}.txt",
                               category="transcript", source="lecture", sha256=sha, lecture_id=lec.id)
        db.add(doc)
        db.flush()
        lec.document_id = doc.id
    for c in list(doc.chunks):
        db.delete(c)
    db.flush()
    # Small passages that break at pauses, so a citation's time points at the right moment.
    buf, start, n, last_end = [], None, 0, None
    for s in segs:
        if buf and (sum(len(x) for x in buf) > 600 or (last_end is not None and s.start_s - last_end > 30)):
            db.add(DocumentChunk(document_id=doc.id, ordinal=n, start_s=start, text=" ".join(buf)))
            n, buf, start = n + 1, [], None
        if start is None:
            start = s.start_s
        buf.append(s.text)
        last_end = s.end_s
    if buf:
        db.add(DocumentChunk(document_id=doc.id, ordinal=n, start_s=start, text=" ".join(buf)))
    doc.sha256, doc.status, doc.chars = sha, "indexed", len(text)
    db.commit()
    return doc


SUMMARY_PROMPT = (
    "You turn a lecture transcript (lines start with [mm:ss]) into study notes using ONLY what was said. Sections "
    "(omit empty ones): ## Overview, ## Main concepts, ## Definitions, ## Formulas, ## Examples, ## What the "
    "professor emphasised (with [mm:ss] times; include anything said about exams or assignments), ## Possible exam "
    "topics (only topics the lecture covered), ## Unclear or incomplete parts (inaudible, cut off, contradictory). "
    "Never add facts, examples or formulas that weren't said; transcription errors may exist, so don't guess.")


async def summarize(lecture_id: int) -> str:
    from app.academic import llm
    with SessionLocal() as db:
        lec = db.get(Lecture, lecture_id)
        lines = [f"[{fmt_time(s.start_s)}] {s.text}" for s in lec.segments]
        title = lec.title
    if not lines:
        return "The recording had no recognisable speech."
    groups, cur = [], ""
    for line in lines:
        if len(cur) + len(line) > 7000 and cur:
            groups.append(cur)
            cur = ""
        cur += line + "\n"
    groups.append(cur)
    parts = [await llm.generate(SUMMARY_PROMPT, f"Lecture: {title}\n\n{g}", max_tokens=1200) for g in groups[:15]]
    if len(parts) == 1:
        return parts[0]
    return await llm.generate(SUMMARY_PROMPT + " Merge these partial notes of one lecture into one set of notes.",
                              "\n\n---\n\n".join(parts), max_tokens=1800)


@jobs.handler("transcribe")
async def _job(app_state, job_id: int, lecture_id: int) -> str:
    import asyncio
    from app.academic.llm import ModelUnavailable
    msg = await asyncio.to_thread(_transcribe_sync, job_id, lecture_id)
    with SessionLocal() as db:
        lec = db.get(Lecture, lecture_id)
        if lec is None:
            return msg
        build_transcript_document(db, lec)
        lec.status = "summarizing"
        db.commit()
    try:
        summary = await summarize(lecture_id)
    except ModelUnavailable as e:
        summary = None
        msg += f"; summary skipped ({e})"
    with SessionLocal() as db:
        lec = db.get(Lecture, lecture_id)
        lec.summary, lec.status, lec.progress = summary, "done", 1.0
        db.commit()
        title, course = lec.title, lec.course_id
        from app.services import assistant
        assistant.deliver(db, "assistant_info", f"lecture:ready:{lecture_id}", f"Lecture ready: {title}",
                          (summary or "Transcript ready (the summary couldn't be written).")[:3000])
    return msg


def lecture_out(lec: Lecture, tz=None) -> dict:
    return {"lecture_id": lec.id, "title": lec.title, "recorded_on": lec.recorded_on.isoformat() if lec.recorded_on
            else None, "length": fmt_time(lec.duration_s) if lec.duration_s else None, "status": lec.status,
            "progress_percent": round(100 * (lec.progress or 0)), "error": lec.error,
            "document_id": lec.document_id}


def find_lecture(db: Session, ref: str | None, course_id: int | None = None) -> Lecture:
    q = select(Lecture).order_by(Lecture.recorded_on.desc(), Lecture.id.desc())
    if course_id:
        q = q.where(Lecture.course_id == course_id)
    rows = list(db.scalars(q))
    if not rows:
        raise LookupError("No lecture recordings yet. Send one to the bot or upload it in the app.")
    if not ref or ref.lower() in ("last", "latest", "yesterday", "today", "recent"):
        return rows[0]
    if ref.isdigit() and db.get(Lecture, int(ref)):
        return db.get(Lecture, int(ref))
    words = [w for w in ref.lower().split() if len(w) > 2]
    scored = sorted(((sum(1 for w in words if w in l.title.lower()), l) for l in rows), key=lambda x: -x[0])
    if scored[0][0] == 0:
        raise LookupError("No lecture matches that. Lectures: " + "; ".join(l.title for l in rows[:8]))
    return scored[0][1]


def correct_segment(db: Session, segment_id: int, text: str) -> TranscriptSegment:
    s = db.get(TranscriptSegment, segment_id)
    if s is None:
        raise LookupError(f"No transcript segment {segment_id}")
    s.text, s.corrected = text.strip()[:4000], True
    db.flush()
    build_transcript_document(db, s.lecture)
    return s


def delete_lecture(db: Session, lecture_id: int) -> str:
    """Remove a lecture: its transcript document, segments, the row, and the audio file (no orphans left)."""
    from app.academic import documents as docs
    x = db.get(Lecture, lecture_id)
    if x is None:
        raise LectureError(f"No lecture {lecture_id}")
    title, path, doc_id = x.title, x.audio_path, x.document_id
    if doc_id and db.get(AcademicDocument, doc_id):
        docs.delete_document(db, doc_id)
    db.delete(db.get(Lecture, lecture_id))
    db.commit()
    still_used = db.scalar(select(Lecture.id).where(Lecture.audio_path == path))
    if path and not still_used:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
    return title
