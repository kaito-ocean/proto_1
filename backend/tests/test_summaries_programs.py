"""Group summaries (recording, retention, who may read what) and approved programs (owner-only, confirmed)."""

import asyncio
import json
import os
import stat
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.ai.agent import resolve_action
from app.db.models import ApprovedProgram, AssistantUser, PendingAction, TelegramGroupMessage, utcnow
from app.db.session import SessionLocal
from app.security import rbac
from app.security.rbac import Category
from app.services import group_messages
from tests.test_telegram import GROUP, GUEST, OTHER, OWNER, FakeTelegram, added_by, gmsg, msg, tg  # noqa: F401


def plain(frm, text, mid):
    return {"update_id": 20, "message": {"message_id": mid, "text": text,
                                         "chat": {"id": GROUP, "type": "supergroup", "title": "Study group"},
                                         "from": {"id": frm, "is_bot": False, "first_name": f"N{frm}"}}}


def stored():
    with SessionLocal() as db:
        return [(m.from_id, m.text) for m in db.scalars(select(TelegramGroupMessage).order_by(TelegramGroupMessage.id))]


def test_records_only_allowed_groups_with_recording_on(tg):
    tg.run(plain(GUEST, "before the bot was allowed", 1))
    assert stored() == []
    tg.run(added_by(OWNER))
    assert "30 days" in tg.texts(GROUP)[-1]  # the group is told
    tg.run(plain(GUEST, "exam moved to Friday", 2), plain(GUEST, "exam moved to Friday", 2))  # duplicate delivery
    assert stored() == [(GUEST, "exam moved to Friday")]
    tg.client.put(f"/api/telegram/groups/{GROUP}/record", json={"record": False})
    assert stored() == []  # turning it off deletes what was kept
    tg.run(plain(GUEST, "not kept", 3))
    assert stored() == []


def test_old_messages_are_purged_and_leaving_forgets(tg):
    tg.run(added_by(OWNER), plain(GUEST, "old", 1), plain(GUEST, "new", 2))
    with SessionLocal() as db:
        db.execute(update(TelegramGroupMessage).where(TelegramGroupMessage.text == "old")
                   .values(created_at=utcnow() - timedelta(days=31)))
        db.commit()
        assert group_messages.purge(db) == 1
    assert stored() == [(GUEST, "new")]
    tg.client.delete(f"/api/telegram/groups/{GROUP}")
    assert stored() == []


def test_owner_gets_summary_in_private_chat(tg):
    tg.run(added_by(OWNER), plain(GUEST, "Meeting is at 5pm", 1), plain(OTHER, "I'll bring snacks", 2))
    llm = tg.client.app.state.llm
    llm.script = [[("get_group_messages", {"group": "study"})], "Summary: meeting at 5, snacks covered."]
    tg.run(msg(OWNER, "summarise the study group"))
    result = [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"][-1]
    assert result["message_count"] == 2 and "Meeting is at 5pm" in result["messages"][0]
    assert tg.texts(OWNER)[-1].startswith("Summary")


def test_summaries_not_available_inside_groups(tg):
    tg.run(added_by(OWNER), plain(GUEST, "secret plans", 1))
    llm = tg.client.app.state.llm
    llm.script = [[("get_group_messages", {"group": "study"})], "no"]
    tg.run(gmsg(OWNER, "summarise this group"))
    assert "get_group_messages" not in {t["function"]["name"] for t in llm.last_tools}
    result = [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"][-1]
    assert "group chats" in result["error"]


def test_guest_summaries_need_category_and_membership(tg):
    tg.run(added_by(OWNER), plain(OTHER, "hello group", 1))
    with SessionLocal() as db:
        for tg_id in (GUEST, OTHER):
            u = rbac.register(db, tg_id, display_name=str(tg_id))
            rbac.approve(db, u.id, [Category.GENERAL_AI])
    llm = tg.client.app.state.llm
    llm.script = [[("get_group_messages", {"group": "study"})], "x"]
    tg.run(msg(OTHER, "summarise study group"))
    assert "access" in [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"][-1]["error"]
    with SessionLocal() as db:
        for tg_id in (GUEST, OTHER):
            uid = db.scalar(select(AssistantUser.id).where(AssistantUser.telegram_user_id == tg_id))
            rbac.set_categories(db, uid, [Category.GENERAL_AI, Category.GROUP_SUMMARIES])
    llm.script = [[("get_group_messages", {"group": "study"})], "x"]
    tg.run(msg(OTHER, "summarise study group"))  # posts in the group: allowed
    assert [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"][-1]["message_count"] == 1
    llm.script = [[("get_group_messages", {"group": "study"})], "x"]
    tg.run(msg(GUEST, "summarise study group"))  # never posted there: the group isn't visible
    assert "No matching group" in [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"][-1]["error"]


@pytest.fixture
def script(tmp_path):
    path = tmp_path / "hello.sh"
    path.write_text("#!/bin/sh\necho \"hello $1\"\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_programs_api_validates(client, script, tmp_path):
    assert client.post("/api/programs", json={"name": "rm", "path": "rm -rf /"}).status_code == 422
    assert client.post("/api/programs", json={"name": "x", "path": str(tmp_path / "nope")}).status_code == 422
    plain_file = tmp_path / "data.txt"
    plain_file.write_text("x")
    assert client.post("/api/programs", json={"name": "x", "path": str(plain_file)}).status_code == 422
    r = client.post("/api/programs", json={"name": "Hello", "path": script, "args": ["world"]})
    assert r.status_code == 201
    assert client.post("/api/programs", json={"name": "Hello", "path": script}).status_code == 422
    assert [p["name"] for p in client.get("/api/programs").json()] == ["Hello"]
    assert client.delete(f"/api/programs/{r.json()['id']}").status_code == 204


def test_owner_runs_program_only_after_confirm_with_fixed_args(tg, script):
    tg.client.post("/api/programs", json={"name": "Hello", "path": script, "args": ["world"]})
    llm = tg.client.app.state.llm
    llm.script = [[("run_program", {"name": "Hello", "args": "; rm -rf ~"})], "x"]  # extra arguments are refused
    tg.run(msg(OWNER, "run hello"))
    assert "error" in [json.loads(m["content"]) for m in llm.last_messages if m["role"] == "tool"][-1]
    llm.script = [[("run_program", {"name": "Hello"})], "Confirm below."]
    tg.run(msg(OWNER, "run hello"))
    card = tg.sent(OWNER)[-1]
    assert "Hello" in card["text"] and "rm -rf" not in card["text"]
    with SessionLocal() as db:
        aid = db.scalar(select(PendingAction.id))
        assert db.scalar(select(ApprovedProgram.last_run_at)) is None  # nothing ran yet
    tg.run({"update_id": 5, "callback_query": {"id": "cb", "data": f"act:{aid}:c", "from": {"id": OWNER},
                                               "message": {"message_id": 1, "chat": {"id": OWNER}}}})
    with SessionLocal() as db:
        pa = db.get(PendingAction, aid)
        assert pa.status.value == "executed" and pa.result["output"] == "hello world"


def test_nobody_else_can_list_or_run_programs(tg, script):
    tg.client.post("/api/programs", json={"name": "Hello", "path": script})
    with SessionLocal() as db:
        u = rbac.register(db, GUEST, display_name="g")
        rbac.approve(db, u.id, list(Category))  # even with every category
    llm = tg.client.app.state.llm
    llm.script = [[("list_programs", {}), ("run_program", {"name": "Hello"})], "no"]
    tg.run(msg(GUEST, "run hello"))
    names = {t["function"]["name"] for t in llm.last_tools}
    assert not names & {"list_programs", "run_program"}
    errors = [json.loads(m["content"])["error"] for m in llm.last_messages if m["role"] == "tool"]
    assert len(errors) == 2 and all("owner" in e for e in errors)
    with SessionLocal() as db:
        assert db.query(PendingAction).count() == 0
    tg.client.post("/api/programs", json={"name": "x", "path": script})
    tg.run(added_by(OWNER))
    llm.script = [[("run_program", {"name": "Hello"})], "no"]
    tg.run(gmsg(OWNER, "run hello"))  # the owner, but in a group
    with SessionLocal() as db:
        assert db.query(PendingAction).count() == 0
