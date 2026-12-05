"""Background schedules for the agent, stored in the database (they survive restarts; a run missed while the Mac
was off or asleep happens once at the next opportunity, never as a burst).

Built-in schedules (follow Settings → Agent): discovery research, the discovery digest, the weekly report,
the morning deadline check and the evening habit check. The user can add monitoring and custom schedules.

Runs happen inside the backend, which keeps running while sudoAI is in the menu bar (window closed). macOS does
not run anything while the Mac is asleep or sudoAI is quit, so those runs are delayed, not guaranteed.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import daily, journal, memory, notify
from app.agent import settings as agent_settings
from app.db.models import (AgentJournal, AgentNote, AgentReport, AgentSchedule, AgentTask, Conversation, Discovery,
                           utcnow)
from app.db.session import SessionLocal
from app.services.common import user_tz

log = logging.getLogger(__name__)

BUILTIN = {
    "discovery": "Discovery research",
    "discovery_digest": "Discovery digest",
    "weekly_report": "Weekly agent report",
    "deadline_check": "Deadline and conflict check",
    "habit_analysis": "Habit check",
}
KINDS = set(BUILTIN) | {"monitor", "custom"}


def next_run(s: AgentSchedule, after: datetime, tz) -> datetime:
    if s.every_minutes:
        return after + timedelta(minutes=s.every_minutes)
    hh, mm = (int(x) for x in (s.at_time or "09:00").split(":"))
    local = after.astimezone(tz)
    cand = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    for _ in range(8):
        if cand > local and (s.weekday is None or cand.weekday() == s.weekday):
            return cand.astimezone(after.tzinfo)
        cand = (cand + timedelta(days=1)).replace(hour=hh, minute=mm)
    return (local + timedelta(days=1)).astimezone(after.tzinfo)


def ensure_builtins(db: Session) -> None:
    """Create/update the built-in schedules from the settings (frequency, digest period, on/off)."""
    s = agent_settings.get(db)
    tz = user_tz(db)
    want = {
        "discovery": dict(every_minutes=int(s.discovery.every_hours * 60), at_time=None, weekday=None,
                          enabled=s.discovery.enabled, respect_quiet=True),
        "discovery_digest": dict(every_minutes=None, at_time="18:00",
                                 weekday=None if s.discovery.digest == "daily" else 6, enabled=s.discovery.enabled,
                                 respect_quiet=True),
        "weekly_report": dict(every_minutes=None, at_time="19:00", weekday=6, respect_quiet=True),
        "deadline_check": dict(every_minutes=None, at_time="07:15", weekday=None, respect_quiet=True),
        "habit_analysis": dict(every_minutes=None, at_time="20:30", weekday=None, respect_quiet=True),
    }
    rows = {r.kind: r for r in db.scalars(select(AgentSchedule).where(AgentSchedule.builtin.is_(True)))}
    now = utcnow()
    for kind, cfg in want.items():
        r = rows.get(kind)
        if r is None:
            r = AgentSchedule(name=BUILTIN[kind], kind=kind, builtin=True, enabled=cfg.pop("enabled", True), **cfg)
            db.add(r)
            r.next_run_at = next_run(r, now, tz) if kind != "discovery" else now + timedelta(minutes=10)
        else:
            changed = False
            # Only what Settings → Agent controls is synced; the time and quiet-hours choice stay as the user set them.
            cfg = {k: v for k, v in cfg.items() if k in ("enabled", "every_minutes")
                   or (k == "weekday" and kind == "discovery_digest")
                   or (k == "at_time" and kind == "discovery_digest" and r.at_time is None)}
            for k, v in cfg.items():
                if k == "enabled":
                    if r.enabled != v:
                        r.enabled, changed = v, True
                elif getattr(r, k) != v:
                    setattr(r, k, v)
                    changed = True
            if changed:
                r.next_run_at = next_run(r, now, tz)
    db.commit()


def _quiet_end(db: Session, now: datetime) -> datetime:
    n = agent_settings.get(db).notify
    tz = user_tz(db)
    hh, mm = (int(x) for x in n.quiet_end.split(":"))
    local = now.astimezone(tz)
    end = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if end <= local:
        end += timedelta(days=1)
    return end.astimezone(now.tzinfo)


async def tick(app_state, now: datetime | None = None) -> list[str]:
    """Run whatever is due. Returns what ran (for tests and logs)."""
    now = now or utcnow()
    ran = []
    with SessionLocal() as db:
        if not agent_settings.get(db).enabled:
            return ran
        ensure_builtins(db)
        due = [r.id for r in db.scalars(select(AgentSchedule).where(AgentSchedule.enabled.is_(True),
                                                                    AgentSchedule.next_run_at <= now))]
    for sid in due:
        with SessionLocal() as db:
            r = db.get(AgentSchedule, sid)
            tz = user_tz(db)
            if r.respect_quiet and notify.in_quiet(db, now) and r.kind not in ("deadline_check",):
                r.next_run_at = _quiet_end(db, now) + timedelta(minutes=5)
                r.last_status = "Waited for quiet hours to end"
                db.commit()
                continue
            try:
                status = await RUNS[r.kind](app_state, db, r, now)
            except Exception as e:
                log.exception("Schedule %s failed", r.name)
                status = f"Failed: {type(e).__name__}"
            r = db.get(AgentSchedule, sid)
            r.last_run_at, r.last_status = now, (status or "Done")[:300]
            if not (status or "").startswith("Retry"):
                r.next_run_at = next_run(r, now, tz)
            db.commit()
            ran.append(f"{r.kind}: {status}")
    return ran


async def _ai_ready(app_state, db: Session) -> bool:
    from app.services import settings as settings_svc
    ai = settings_svc.get_ai(db, app_state.config)
    try:
        wake = getattr(app_state.llm, "wake", None)
        if wake is not None:
            await wake(ai.ollama_url)  # idle mode may have stopped it: a scheduled task starts it again
        await app_state.llm.version(ai.ollama_url)
        return True
    except Exception:
        return False


def _retry_later(r: AgentSchedule, now: datetime, minutes: int, why: str) -> str:
    r.next_run_at = now + timedelta(minutes=minutes)
    return f"Retry: {why}"


# ---------------------------------------------------------------- the jobs

async def run_discovery(app_state, db: Session, r: AgentSchedule, now: datetime) -> str:
    s = agent_settings.get(db)
    if not s.discovery.enabled:
        return "Discovery is off"
    if db.scalar(select(AgentTask.id).where(AgentTask.status.in_(("queued", "running", "waiting_approval")))):
        return _retry_later(r, now, 30, "another agent task is running")
    if not await _ai_ready(app_state, db):
        return _retry_later(r, now, 60, "the AI is off (start it on the Dashboard)")
    pick = await pick_topic(app_state, db)
    if not pick:
        journal.log(db, category="discovery", action="Looked for a new topic to explore", status="failed",
                    outcome="The model didn't suggest a usable topic")
        return "No topic"
    from app.agent.runner import create_task
    objective = (f"Explore “{pick['topic']}”. Why it may interest the user: {pick['why']} "
                 f"(interest: {pick['interest']}). Find reliable sources, compare perspectives, note connections to "
                 "their other interests, and save it as a discovery if it's genuinely worth showing.")
    t = create_task(db, objective, kind="discovery", title=f"Discover: {pick['topic']}"[:200], origin="discovery",
                    schedule_id=r.id, project=pick.get("interest"))
    journal.log(db, category="discovery", action=f"Chose a topic to explore: {pick['topic']}", task=t,
                status="completed", purpose=pick["why"][:500], outcome=f"Started discovery task {t.id}")
    return f"Started task {t.id}: {pick['topic']}"


TOPIC_PROMPT = (
    "You pick ONE specific, genuinely interesting topic for the user to learn about next, based on their interests "
    "and recent activity below. Prefer concrete, current, surprising topics over generic ones. Don't repeat or "
    "closely resemble a topic in 'Already explored'. Reply with JSON only: "
    '{"topic": "...", "interest": "<which interest it relates to>", "why": "<one sentence: why this user would care>"}')


async def pick_topic(app_state, db: Session) -> dict | None:
    s = agent_settings.get(db)
    mems = memory.recall(db, " ".join(s.discovery.interests), k=8, categories={"objective", "project", "research",
                                                                              "preference"}, mark_used=False)
    notes = [n.title for n in db.scalars(select(AgentNote).order_by(AgentNote.updated_at.desc()).limit(10))]
    chats = [c.title for c in db.scalars(select(Conversation).where(Conversation.title != "New conversation",
                                                                   Conversation.assistant_user_id.is_(None))
                                         .order_by(Conversation.updated_at.desc()).limit(10))]
    done = [d.topic for d in db.scalars(select(Discovery).order_by(Discovery.id.desc()).limit(40))]
    done += [t.title.removeprefix("Discover: ") for t in db.scalars(
        select(AgentTask).where(AgentTask.kind == "discovery").order_by(AgentTask.id.desc()).limit(40))]
    facts = "\n".join([
        "Interests: " + "; ".join(s.discovery.interests),
        "Things known about the user: " + ("; ".join(m.content for m in mems) or "none"),
        "Recent research notes: " + ("; ".join(notes) or "none"),
        "Recent chat topics: " + ("; ".join(chats) or "none"),
        "Already explored: " + ("; ".join(dict.fromkeys(done)) or "none"),
        "Research preferences: " + (s.rules.research_preferences or "none"),
    ])
    from app.agent.runner import Runner
    runner = Runner(app_state)
    task_like = AgentTask(origin="discovery", objective="pick", title="pick", kind="discovery")
    opts = await runner._options(db, task_like, s)
    opts.max_tokens, opts.temperature = 200, 0.8
    try:
        text, _ = await runner._chat([{"role": "system", "content": TOPIC_PROMPT}, {"role": "user", "content": facts}],
                                     None, opts)
    except Exception as e:
        log.info("Topic pick failed: %s", type(e).__name__)
        return None
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        obj = json.loads(m.group(0)) if m else None
    except ValueError:
        obj = None
    if not isinstance(obj, dict) or not str(obj.get("topic", "")).strip():
        return None
    topic = str(obj["topic"]).strip()[:150]
    if any(memory.similarity(topic, d) >= 0.6 for d in done):
        return None
    return {"topic": topic, "interest": str(obj.get("interest") or "")[:100] or s.discovery.interests[0],
            "why": str(obj.get("why") or "Related to your interests")[:400]}


async def run_digest(app_state, db: Session, r: AgentSchedule, now: datetime) -> str:
    items = list(db.scalars(select(Discovery).where(Discovery.reported.is_(False), Discovery.dismissed.is_(False))
                            .order_by(Discovery.score.desc(), Discovery.id)))
    if not items:
        return "Nothing new"
    body = "\n".join(f"- **{d.topic}** ({d.score}/10): {d.description[:160]}" for d in items[:8])
    rep = AgentReport(kind="discovery_digest", title=f"Discoveries — {now.astimezone(user_tz(db)):%b %-d}",
                      objective="Consolidate new discoveries", findings=body,
                      sources=[s for d in items for s in (d.sources or [])][:30],
                      outcome=f"{len(items)} new discover{'y' if len(items) == 1 else 'ies'}",
                      next_steps=[f"Research deeper: {d.topic}" for d in items[:3]])
    db.add(rep)
    for d in items:
        d.reported = True
    db.commit()
    journal.log(db, category="discovery", action="Prepared the discovery digest", status="completed",
                outcome=f"{len(items)} discoveries consolidated into report {rep.id}")
    if agent_settings.get(db).notify.discoveries:
        notify.send(db, "agent_digest", f"agent-digest:{rep.id}", f"{len(items)} new discover"
                    f"{'y' if len(items) == 1 else 'ies'}", body[:900])
    return f"Digest with {len(items)}"


def report_picture(db: Session, findings: str | None) -> dict | None:
    """The UI blocks of a report, drawn (for the Telegram picture)."""
    from app.services.openui import lang, library
    from app.services.openui.text import merge
    trees = []
    for kind, src in lang.split_reply(findings or ""):
        if kind == "ui":
            r = library.render(db, src)
            if r["ok"]:
                trees.append(r["tree"])
    return merge(trees)


def weekly_ui(db: Session, a: dict) -> str:
    """Charts from the real weekly numbers and cards for the open tasks due next (OpenUI; drawn by the app)."""
    from app.ai.tools import _week_charts
    from app.services.analytics import week_report
    from app.services.openui.lang import block
    lines = _week_charts(week_report(db, 0)).split("\n")[1:]
    names = [ln.split(" = ", 1)[0] for ln in lines]
    for i, d in enumerate([d for d in a["deadlines"] if d.get("task_id")][:5]):
        lines.append(f"due{i} = TaskCard({d['task_id']})")
        names.append(f"due{i}")
    if any(n.startswith("due") for n in names):
        lines.append('dueTitle = TextContent("Due in the next 7 days", "large")')
        names.insert(next(i for i, n in enumerate(names) if n.startswith("due")), "dueTitle")
    return block(f"root = Stack([{', '.join(names)}])\n" + "\n".join(lines))


async def run_weekly(app_state, db: Session, r: AgentSchedule, now: datetime) -> str:
    since = now - timedelta(days=7)
    tasks = list(db.scalars(select(AgentTask).where(AgentTask.created_at >= since)))
    done = [t for t in tasks if t.status == "completed"]
    failed = [t for t in tasks if t.status == "failed"]
    notes = list(db.scalars(select(AgentNote).where(AgentNote.updated_at >= since)))
    disc = list(db.scalars(select(Discovery).where(Discovery.created_at >= since)))
    a = daily.analyze(db, 7, now)
    findings = "\n".join([
        f"- Agent tasks: {len(done)} completed, {len(failed)} failed, {len(tasks) - len(done) - len(failed)} other",
        f"- Research notes created or updated: {len(notes)}" + (": " + "; ".join(n.title for n in notes[:6]) if notes else ""),
        f"- Discoveries: {len(disc)}" + (": " + "; ".join(d.topic for d in disc[:6]) if disc else ""),
        f"- Next 7 days: {len(a['deadlines'])} deadlines, {len(a['conflicts'])} conflicts, "
        f"{len(a['overloaded_days'])} overloaded days",
    ])
    rep = AgentReport(kind="weekly", title=f"Weekly report — week of {since.astimezone(user_tz(db)):%b %-d}",
                      objective="Summarize the agent's week and the week ahead",
                      findings=findings + "\n\n" + weekly_ui(db, a),
                      outcome=f"{len(done)} tasks completed", next_steps=a["suggestions"][:5],
                      actions=[{"at": t.created_at.isoformat(), "tool": t.kind, "status": t.status, "summary": t.title}
                               for t in tasks[:30]])
    db.add(rep)
    db.commit()
    journal.log(db, category="analysis", action="Prepared the weekly report", status="completed",
                outcome=f"Report {rep.id}: {len(done)} tasks completed, {len(disc)} discoveries")
    notify.send(db, "agent_done", f"agent-weekly:{rep.id}", rep.title, findings[:800],
                picture=report_picture(db, rep.findings))
    return f"Report {rep.id}"


async def run_deadline_check(app_state, db: Session, r: AgentSchedule, now: datetime) -> str:
    a = daily.analyze(db, 3, now)
    soon = [d for d in a["deadlines"] if d["hours_left"] <= 48]
    lines = [f"{d['title']} — due {d['due']}" + (" (overdue)" if d.get("overdue") else "") for d in soon[:6]]
    lines += [f"Conflict on {c['date']}: {c['conflict']}" for c in a["conflicts"][:3]]
    lines += [f"{o['weekday']} is overloaded ({o['busy_hours']} h)" for o in a["overloaded_days"][:2]]
    journal.log(db, category="analysis", action="Checked upcoming deadlines and schedule conflicts", status="completed",
                outcome="; ".join(lines) if lines else "Nothing due in the next 48 hours and no conflicts",
                purpose="Daily morning check")
    if lines:
        urgent = any(0 <= d["hours_left"] <= 12 for d in soon) or any(d.get("overdue") for d in soon)
        local_day = now.astimezone(user_tz(db)).date()
        notify.send(db, "agent_alert", f"agent-deadlines:{local_day}", "Deadlines and conflicts ahead",
                    "\n".join(f"- {l}" for l in lines), priority="urgent" if urgent else "normal")
    return f"{len(lines)} items"


async def run_habit_check(app_state, db: Session, r: AgentSchedule, now: datetime) -> str:
    today = now.astimezone(user_tz(db)).date()
    hs = daily.habit_status(db, today)
    neglected = [h for h in hs if h.get("neglected")]
    open_today = [h["name"] for h in hs if not h["done_today"]]
    journal.log(db, category="habit analysis", action="Reviewed habits", status="completed", purpose="Evening habit check",
                outcome=(f"Not done today: {', '.join(open_today)}. " if open_today else "All habits done today. ")
                + (f"Neglected: {', '.join(h['name'] for h in neglected)}" if neglected else "None neglected"))
    if neglected:
        notify.send(db, "agent_alert", f"agent-habits:{today}", "Habits slipping",
                    "\n".join(f"- {h['name']}: last done {h['last_done'] or 'never'}" for h in neglected[:5]))
    return f"{len(neglected)} neglected"


async def run_task_schedule(app_state, db: Session, r: AgentSchedule, now: datetime) -> str:
    from app.agent.runner import create_task
    if db.scalar(select(AgentTask.id).where(AgentTask.schedule_id == r.id,
                                            AgentTask.status.in_(("queued", "running", "waiting_approval", "paused")))):
        return "Previous run still open"
    objective = r.objective or r.name
    if r.kind == "monitor":
        last = db.scalar(select(AgentNote).where(AgentNote.topic == r.name).order_by(AgentNote.updated_at.desc()))
        objective = (f"Monitor: {objective}. Look for what's new since the last check"
                     + (f" (see research note {last.id}, append new findings there)" if last else
                        f" and save a research note with topic “{r.name}”") +
                     ". If nothing significant changed, say so and finish.")
    t = create_task(db, objective, kind="research" if r.kind == "monitor" else "scheduled", title=r.name,
                    origin="schedule", schedule_id=r.id)
    return f"Started task {t.id}"


RUNS = {"discovery": run_discovery, "discovery_digest": run_digest, "weekly_report": run_weekly,
        "deadline_check": run_deadline_check, "habit_analysis": run_habit_check, "monitor": run_task_schedule,
        "custom": run_task_schedule}


async def loop(app_state, interval: float = 60.0) -> None:
    import asyncio
    await asyncio.sleep(15)
    with SessionLocal() as db:
        memory.migrate(db)
    while True:
        try:
            await tick(app_state)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Agent scheduler tick failed")
        await asyncio.sleep(interval)
