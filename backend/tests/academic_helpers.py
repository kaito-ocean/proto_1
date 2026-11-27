"""Shared setup for academic tests: a School with two courses and dated work, scripted model, Telegram runner."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.channels.telegram.bot import TelegramBot
from app.channels.telegram.client import TelegramClient
from app.db.session import SessionLocal
from app.security import rbac
from tests.test_telegram import GOOD, FakeTelegram, msg

OWNER, GUEST = 111111111, 222222222
NOW = datetime.now(timezone.utc).replace(microsecond=0)


def iso(hours: float) -> str:
    return (NOW + timedelta(hours=hours)).isoformat()


@pytest.fixture
def school(client, monkeypatch):
    # Tests never call the real embedding model on this Mac (tests that need embeddings fake them).
    from app.academic import llm

    async def no_embeddings(texts, model, timeout=120):
        return None
    monkeypatch.setattr(llm, "embed", no_embeddings)
    client.patch("/api/settings/general", json={"timezone": "America/New_York"})
    fin = client.post("/api/courses", json={"name": "Corporate Finance", "professor": "Prof. Smith",
                                            "schedule": [{"weekday": 0, "start": "09:00", "end": "10:15"}]}).json()
    acc = client.post("/api/courses", json={"name": "Financial Accounting"}).json()
    a = {}
    for course, title, kind, hours in ((fin, "Problem Set 3", "assignment", 30), (fin, "Midterm", "exam", 120),
                                       (fin, "Valuation Project", "project", 200), (acc, "Journal entries", "assignment", 20),
                                       (acc, "Old homework", "assignment", -50)):
        a[title] = client.post("/api/assignments", json={"course_id": course["id"], "title": title, "kind": kind,
                                                         "due_at": iso(hours)}).json()
    client.courses = {"fin": fin, "acc": acc}
    client.work = a
    return client


def ask(client, text, script):
    """One chat turn with a scripted model; returns (tool results, SSE events)."""
    llm = client.app.state.llm
    llm.script = list(script)
    conv = client.post("/api/conversations", json={}).json()["id"]
    body = client.post(f"/api/conversations/{conv}/messages", json={"content": text}).text
    events = [json.loads(l[5:]) for l in body.splitlines() if l.startswith("data:")]
    results = [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"]
    return results, events


def actions(events):
    return [e["action"] for e in events if e["type"] == "action"]


@pytest.fixture
def tg(client):
    with SessionLocal() as db:
        rbac.set_owner_id(db, OWNER)
    fake = FakeTelegram()
    transport = httpx.MockTransport(fake.handler)

    def run(*updates):
        async def go():
            b = TelegramBot(client.app.state, transport=transport)
            b.client = TelegramClient(GOOD, transport)
            b.me = {"id": 1, "is_bot": True, "username": "sudo_test_bot"}
            for u in updates:
                await b.handle_update(u)
            await b.client.aclose()
        asyncio.run(go())
    fake.run = run
    return fake


def said(tg, chat, text):
    """Send a command/message and return everything the bot replied (joined)."""
    n = len(tg.texts(chat))
    tg.run(msg(chat, text))
    return "\n".join(tg.texts(chat)[n:])
