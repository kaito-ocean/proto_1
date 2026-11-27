"""Phase 7: lecture recordings → resumable windowed transcription → searchable transcript → summary."""

import asyncio
import os
import subprocess
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.academic import jobs, lectures, retrieval
from app.db.models import AcademicJob, Lecture, Notification, TranscriptSegment
from app.db.session import SessionLocal
from tests.academic_helpers import OWNER, ask, said, school, tg  # noqa: F401


class FakeEngine:
    fail_on_window = None
    calls = 0

    def __init__(self, *a):
        pass

    def load_audio(self, path):
        return [0.0] * (21 * 60 * lectures.SAMPLE_RATE)       # 21 minutes → three 10-minute windows

    def transcribe(self, audio):
        FakeEngine.calls += 1
        if FakeEngine.fail_on_window == FakeEngine.calls:
            FakeEngine.fail_on_window = None
            FakeEngine.calls -= 1                                    # the window is redone after the restart
            raise RuntimeError("power cut")
        n = FakeEngine.calls
        text = {1: "Today we cover bond valuation. The price is the present value of coupons.",
                2: "Remember: the final exam covers chapters five to eight.",
                3: "Duration measures interest rate sensitivity."}.get(n, "More.")
        return [(5.0, 12.0, text)]

    def close(self):
        pass


@pytest.fixture
def fake_engine(monkeypatch):
    FakeEngine.calls, FakeEngine.fail_on_window = 0, None
    monkeypatch.setattr(lectures, "make_engine", lambda m, d: FakeEngine())
    return FakeEngine


def add(school, name="Finance lecture 5.m4a", data=b"audio-bytes"):
    with SessionLocal() as db:
        lec, created = lectures.add_lecture(db, data, name, course_id=school.courses["fin"]["id"])
        return lec.id, created


def test_transcribe_resume_search_and_summary(school, fake_engine):
    lid, created = add(school)
    assert created and add(school)[1] is False                          # same recording: no duplicate
    fake_engine.fail_on_window = 2                                       # crash during the 2nd window
    school.app.state.llm.reply = ["## Overview\nBond valuation. ## What the professor emphasised\n[10:05] final "
                                  "covers chapters 5-8"]
    asyncio.run(jobs.run_next(school.app.state))
    with SessionLocal() as db:
        lec = db.get(Lecture, lid)
        assert lec.done_until_s == 600 and db.scalar(select(func.count()).select_from(TranscriptSegment)) == 1
        assert db.scalar(select(AcademicJob).where(AcademicJob.kind == "transcribe")).status == "queued"  # retried
    asyncio.run(jobs.run_all(school.app.state))
    with SessionLocal() as db:
        lec = db.get(Lecture, lid)
        segs = [(s.start_s, s.text[:10]) for s in lec.segments]
        assert segs == [(5.0, "Today we c"), (605.0, "Remember: "), (1205.0, "Duration m")]   # resumed, no repeats
        assert lec.status == "done" and lec.duration_s == 1260 and "chapters 5-8" in lec.summary
        hits = asyncio.run(retrieval.search(db, "what is on the final exam", category="transcript"))
        assert hits and hits[0].citation().startswith("Lecture: Finance lecture 5, 10:05")
        assert db.scalar(select(Notification).where(Notification.dedupe_key == f"lecture:ready:{lid}"))
    prompt = school.app.state.llm.last_messages[1]["content"]
    assert "[10:05] Remember: the final exam" in prompt                  # model saw timestamps


def test_tools_corrections_and_telegram(school, fake_engine, tg, monkeypatch):
    lid, _ = add(school)
    school.app.state.llm.reply = ["## Overview\nBonds."]
    asyncio.run(jobs.run_all(school.app.state))
    results, _ = ask(school, "what did the professor say about the final?",
                     [[("search_lectures", {"query": "final exam"})], "ok"])
    assert "10:05" in results[0]["sources"][0]["citation"]
    results, _ = ask(school, "summarize my last finance lecture", [[("lecture_summary", {"course": "finance"})], "ok"])
    assert results[0]["summary"].startswith("## Overview")
    results, _ = ask(school, "show the transcript", [[("lecture_transcript", {"from_minute": 9, "to_minute": 11})], "ok"])
    assert results[0]["lines"][0].startswith("[10:05]")
    with SessionLocal() as db:
        seg = db.scalar(select(TranscriptSegment).where(TranscriptSegment.start_s == 605.0))
        lectures.correct_segment(db, seg.id, "Remember: the final covers chapters five to nine.")
        hits = asyncio.run(retrieval.search(db, "chapters five to nine", category="transcript"))
        assert "nine" in hits[0].text
    assert "Finance lecture 5" in said(tg, OWNER, "/transcribe")
    assert "Bonds" in said(tg, OWNER, "/lecture_summary finance")

    async def fake_download(self, file_id, limit=20_000_000):
        return b"voice-note", "voice/file_9.oga"
    from app.channels.telegram.client import TelegramClient
    monkeypatch.setattr(TelegramClient, "download", fake_download)
    tg.run({"update_id": 11, "message": {"message_id": 7, "chat": {"id": OWNER, "type": "private"},
                                         "from": {"id": OWNER, "first_name": "Me"}, "caption": "accounting",
                                         "voice": {"file_id": "v1", "duration": 30}}})
    assert "Saved the recording for Financial Accounting" in tg.texts(OWNER)[-1]


@pytest.mark.skipif(not os.environ.get("RUN_WHISPER"), reason="set RUN_WHISPER=1 to run the real Whisper model")
def test_real_whisper(school):
    tmp = Path(tempfile.mkdtemp()) / "l.aiff"
    subprocess.run(["say", "-o", str(tmp), "Today we discuss net present value. The final exam is on December "
                    "twelfth."], check=True)
    lid, _ = add(school, "real.aiff", tmp.read_bytes())
    school.app.state.llm.reply = ["## Overview\nNPV."]
    asyncio.run(jobs.run_all(school.app.state))
    with SessionLocal() as db:
        text = " ".join(s.text for s in db.get(Lecture, lid).segments).lower()
    assert "net present value" in text and "december" in text
