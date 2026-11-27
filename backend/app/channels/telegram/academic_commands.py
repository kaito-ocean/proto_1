"""Telegram academic commands. Each module registers (permission, category, handler) in HANDLERS; the bot
authorizes the command first, then calls handler(app_state, principal, args) -> HTML text."""

from __future__ import annotations

from app.academic import context as actx
from app.academic import manager
from app.channels.telegram.format import esc, md_to_html
from app.db.session import SessionLocal
from app.security.rbac import Category, Perm
from app.services.common import user_tz

HANDLERS: dict[str, tuple] = {}
HELP: list[str] = []


def command(name: str, perm: Perm = Perm.AUTHORIZED_READ, category: Category | None = Category.ACADEMICS,
            help_text: str | None = None):
    def deco(fn):
        HANDLERS[name] = (perm, category, fn)
        if help_text:
            HELP.append(f"/{name}{help_text}")
        return fn
    return deco


def _lines(items: list[str], empty: str) -> str:
    return "\n".join(items) if items else empty


def _work(r: dict) -> str:
    bits = [f"<b>{esc(r['title'])}</b>", esc(r.get("course") or ""), esc(r.get("due") or "no due date")]
    if r.get("progress"):
        bits.append(esc(r["progress"]))
    return "• " + " — ".join(b for b in bits if b)


@command("academic", help_text=": your academic status")
@command("academic_status")
async def academic_status(app_state, p, args) -> str:
    with SessionLocal() as db:
        s = manager.status(db, user_tz(db))
    lines = ["<b>Academic status</b>",
             f"Courses: {esc(', '.join(s['active_courses']) or 'none')}",
             f"Due in the next 7 days: {s['due_next_7_days']}"
             + (f" ({esc(', '.join(f'{k} {v}' for k, v in s['per_course_next_7_days'].items()))})"
                if s["per_course_next_7_days"] else ""),
             f"Overdue: {len(s['overdue'])}", f"Flashcards due: {s['flashcards_due']}",
             f"Study this week: {s['study_hours_this_week']} h · planned sessions: {s['planned_study_sessions']}"]
    if s["exams_next_3_weeks"]:
        lines.append("\n<b>Exams</b>\n" + "\n".join(_work(r) for r in s["exams_next_3_weeks"]))
    if s["overdue"]:
        lines.append("\n<b>Overdue</b>\n" + "\n".join(_work(r) for r in s["overdue"]))
    return "\n".join(lines)


@command("academic_today", help_text=": today's classes, deadlines and study sessions")
async def academic_today(app_state, p, args) -> str:
    with SessionLocal() as db:
        d = manager.day_view(db, user_tz(db))
    return (f"<b>{esc(d['date'])}</b>\n" + _lines([f"• {esc(x)}" for x in d["schedule"]], "Nothing scheduled.")
            + "\n\n<b>Due today</b>\n" + _lines([_work(r) for r in d["deadlines"]], "Nothing due.")
            + ("\n\n<b>Study sessions</b>\n" + "\n".join(f"• {esc(x['when'])} {esc(x['title'])}"
                                                         for x in d["study_sessions"]) if d["study_sessions"] else ""))


@command("academic_week", help_text=": deadlines for the next 7 days")
async def academic_week(app_state, p, args) -> str:
    with SessionLocal() as db:
        w = manager.week_view(db, user_tz(db))
    parts = [f"<b>{esc(day)}</b>\n" + "\n".join(_work(r) for r in rows) for day, rows in w["deadlines_by_day"].items()]
    return "<b>This week</b>\n" + (_lines(parts, "Nothing due in the next 7 days.")) + (
        "\n\n<b>Overdue</b>\n" + "\n".join(_work(r) for r in w["overdue"]) if w["overdue"] else "")


@command("course_details", help_text=" &lt;course&gt;: one course at a glance")
async def course_details(app_state, p, args) -> str:
    if not args:
        return "Which course? e.g. /course_details finance"
    with SessionLocal() as db:
        try:
            b = manager.course_info(db, " ".join(args), user_tz(db))
        except actx.CourseNotFound as e:
            return esc(str(e))
    lines = [f"<b>{esc(b['name'])}</b>" + (f" — {esc(b['professor'])}" if b.get("professor") else "")]
    if b["class_times"]:
        lines.append("Classes: " + esc(", ".join(b["class_times"])))
    lines.append("\n<b>Upcoming</b>\n" + _lines([_work({**r, "course": None}) for r in b["upcoming"]], "Nothing due."))
    if b["overdue"]:
        lines.append("\n<b>Overdue</b>\n" + "\n".join(_work({**r, "course": None}) for r in b["overdue"]))
    if b["flashcards_due"]:
        lines.append(f"\nFlashcards due: {b['flashcards_due']} (/review)")
    return "\n".join(lines)


@command("academic_sync", perm=Perm.OWNER_ADMIN, category=None, help_text=": refresh Canvas and academic data")
async def academic_sync(app_state, p, args) -> str:
    from app.channels.telegram import canvas_commands
    text = await canvas_commands.canvas_sync(app_state)
    with SessionLocal() as db:
        r = manager.after_canvas_sync(db)
    return text + ("\nAcademic data updated." if r else "")


# ---------- Phase 2: syllabus ----------

@command("course_policies", help_text=" [course]: late work, attendance and integrity rules")
async def course_policies(app_state, p, args) -> str:
    from app.academic import syllabus_facts as sf
    with SessionLocal() as db:
        cid = None
        if args:
            try:
                cid = actx.find_course(db, " ".join(args)).id
            except actx.CourseNotFound as e:
                return esc(str(e))
        rows = [r for cat in ("late_policy", "attendance", "integrity") for r in sf.facts_for(db, cid, cat)]
    if not rows:
        return "No policies found in your syllabuses yet (sync Canvas or upload a syllabus)."
    out, last = [], None
    for f, name in rows:
        if name != last:
            out.append(f"\n<b>{esc(name)}</b>")
            last = name
        tag = "" if f.verified else " <i>(unverified)</i>"
        out.append(f"• <b>{esc(sf.CATEGORIES[f.category])}</b>{tag}: {esc(f.value[:400])}")
    return "<b>Course policies</b>" + "\n".join(out)


@command("syllabus_conflicts", help_text=": syllabus dates that disagree with Canvas")
async def syllabus_conflicts_cmd(app_state, p, args) -> str:
    from app.academic import syllabus_facts as sf
    with SessionLocal() as db:
        c = sf.conflicts(db)
    if not c:
        return "No disagreements between syllabus dates and Canvas."
    return "<b>Date conflicts</b>\n" + "\n".join(
        f"• <b>{esc(x['course'])} {esc(x['item'])}</b>: syllabus says {esc(x['syllabus_says'])}; "
        + "; ".join(f"{esc(e['source'])} says {esc(e['date'])}" for e in x["elsewhere"]) for x in c) + \
        "\n<i>sudoAI doesn't pick one: check with your instructor.</i>"


# ---------- Phase 3: assignments ----------

@command("assignment_breakdown", perm=Perm.OWNER_WRITE, category=None,
         help_text=" &lt;assignment&gt;: split it into steps (you confirm)")
async def assignment_breakdown(app_state, p, args) -> str | tuple:
    from app.academic import breakdown as bd
    from app.academic.llm import ModelUnavailable
    from app.ai.tools import TOOLS, ToolContext, describe, parse_args
    from app.channels import guest_chat
    from app.db.models import PendingAction
    if not args:
        return "Which assignment? e.g. /assignment_breakdown research report"
    with SessionLocal() as db:
        tz = user_tz(db)
        try:
            a = bd.find_assignment(db, " ".join(args))
            d = await bd.draft(db, a, tz)
        except (bd.AssignmentNotFound, ModelUnavailable) as e:
            return esc(str(e))
        tool = TOOLS["save_assignment_steps"]
        raw = {"draft_id": d["draft_id"]}
        summary = describe(tool, ToolContext(db=db, tz=tz, principal=p), parse_args(tool, raw, tz))
        pa = PendingAction(conversation_id=guest_chat.conversation_for(p), tool_name=tool.name, arguments=raw,
                           summary=summary[:500])
        db.add(pa)
        db.commit()
        aid = pa.id
    lines = [f"<b>{esc(d['assignment'])}</b> — {esc(d['course'] or '')}", f"<i>{esc(d['note'])}</i>"]
    lines += [f"{s['step']}. {esc(s['title'])} — {s['minutes']} min" + (f" (by {esc(s['due'])})" if s.get("due") else "")
              for s in d["steps"]]
    lines.append(f"Total: {esc(d['total'])}")
    return "\n".join(lines), [[{"text": "✅ Save steps", "callback_data": f"act:{aid}:c"},
                                {"text": "Cancel", "callback_data": f"act:{aid}:x"}]]


@command("assignment_progress", help_text=" [assignment]: steps and what's left")
async def assignment_progress(app_state, p, args) -> str:
    from app.academic import breakdown as bd
    with SessionLocal() as db:
        tz = user_tz(db)
        if not args:
            w = bd.workload(db, tz)
            lines = [f"<b>Work left: {w['total_remaining_hours']} h</b>"] + [
                f"• {esc(r['title'])} ({esc(r['course'] or '')}) — {r['remaining_minutes'] // 60} h "
                f"{r['remaining_minutes'] % 60} min" + (" ⚠️ behind" if r.get("behind_on") else "")
                for r in w["assignments"][:15]]
            return "\n".join(lines)
        try:
            info = bd.analyze(db, bd.find_assignment(db, " ".join(args)), tz)
        except bd.AssignmentNotFound as e:
            return esc(str(e))
    lines = [f"<b>{esc(info['title'])}</b> — due {esc(info['due'] or 'no date')}",
             f"Estimated work: {esc(info['estimated_work'])}"]
    if info["steps"]:
        lines.append(f"Progress: {info.get('progress_percent', 0)}%")
        lines += [("✅ " if s["done"] else "▫️ ") + f"{s['step']}. {esc(s['title'])} ({s['minutes']} min)"
                  for s in info["steps"]]
    else:
        lines.append(f"No steps yet. /assignment_breakdown {esc(info['title'])}")
    if info["behind_schedule"]:
        lines.append("⚠️ Behind on: " + esc(", ".join(info["behind_schedule"])))
    return "\n".join(lines)


# ---------- Phase 4: study planner ----------

def _plan_card(p, plan_id: str, n: int, tz, db) -> list:
    from app.ai.tools import TOOLS, ToolContext, describe, parse_args
    from app.channels import guest_chat
    from app.db.models import PendingAction
    tool = TOOLS["schedule_study_plan"]
    raw = {"plan_id": plan_id}
    summary = describe(tool, ToolContext(db=db, tz=tz, principal=p), parse_args(tool, raw, tz))
    pa = PendingAction(conversation_id=guest_chat.conversation_for(p), tool_name=tool.name, arguments=raw,
                       summary=summary[:500])
    db.add(pa)
    db.commit()
    return [[{"text": f"📅 Add {n} sessions to calendar", "callback_data": f"act:{pa.id}:c"},
             {"text": "Not now", "callback_data": f"act:{pa.id}:x"}]]


async def _plan(app_state, p, days: int, replan: bool = False):
    from app.academic import planner as pl
    gcal = getattr(app_state, "gcal", None)
    gcal = gcal if gcal is not None and getattr(gcal.auth, "connected", False) else None
    with SessionLocal() as db:
        tz = user_tz(db)
        missed = pl.mark_missed(db) if replan else []
        plan = await pl.build(db, gcal, tz, days=days)
        pid = pl.save_proposal(db, plan)
        rows = pl.proposal(db, pid) if plan["sessions"] else []
        lines = [f"<b>Study plan · {esc(plan['window'])}</b>"]
        if missed:
            lines.append("Missed (re-planned): " + esc(", ".join(missed)))
        day = None
        for r in rows:
            d = r.start_at.astimezone(tz).strftime("%a %b %-d")
            if d != day:
                lines.append(f"\n<b>{d}</b>")
                day = d
            lines.append(f"• {r.start_at.astimezone(tz):%H:%M}–{r.end_at.astimezone(tz):%H:%M} {esc(r.title[7:])}")
        if not rows:
            lines.append("No free time or nothing to plan in this window.")
        for sf_ in plan["shortfalls"]:
            lines.append(f"⚠️ {esc(sf_['title'])}: {sf_['hours_short']} h short before it's due ({esc(sf_['due'])})")
        buttons = _plan_card(p, pid, len(rows), tz, db) if rows else None
    return ("\n".join(lines), buttons) if buttons else "\n".join(lines)


@command("studyplan", perm=Perm.OWNER_WRITE, category=None, help_text=": plan study sessions for the week")
@command("plan_week", perm=Perm.OWNER_WRITE, category=None)
async def plan_week_cmd(app_state, p, args):
    return await _plan(app_state, p, 7)


@command("plan_today", perm=Perm.OWNER_WRITE, category=None, help_text=": study sessions for today")
async def plan_today_cmd(app_state, p, args):
    return await _plan(app_state, p, 1)


@command("replan", perm=Perm.OWNER_WRITE, category=None, help_text=": re-plan after missed sessions or changes")
async def replan_cmd(app_state, p, args):
    return await _plan(app_state, p, 7, replan=True)


@command("priorities", help_text=": what to work on first, and why")
async def priorities_cmd(app_state, p, args) -> str:
    from app.academic import priority as prio
    with SessionLocal() as db:
        tz = user_tz(db)
        rows = [prio.explain(x, tz) for x in prio.score_all(db, horizon_days=21)[:10]]
    if not rows:
        return "Nothing open. 🎉"
    return "<b>Priorities</b>\n" + "\n".join(
        f"{i + 1}. <b>{esc(r['title'])}</b> ({esc(r['course'] or '')}) — {r['score']:g} · {esc(r['group'])}\n"
        f"   <i>{esc(r['why'])}</i>" for i, r in enumerate(rows))


@command("study_time", help_text=": study hours this week by course")
async def study_time_cmd(app_state, p, args) -> str:
    from datetime import timedelta
    from sqlalchemy import select
    from app.db.models import Course, StudySession, utcnow
    now = utcnow()
    with SessionLocal() as db:
        rows = list(db.scalars(select(StudySession).where(StudySession.start_at >= now - timedelta(days=7),
                                                          StudySession.status.in_(("done", "missed")))))
        by: dict[str, float] = {}
        for r in rows:
            if r.status == "done":
                c = db.get(Course, r.course_id) if r.course_id else None
                by[c.name if c else "Other"] = by.get(c.name if c else "Other", 0) + (
                    r.minutes_done or (r.end_at - r.start_at).seconds // 60) / 60
        missed = sum(1 for r in rows if r.status == "missed")
    lines = [f"<b>Study, last 7 days: {round(sum(by.values()), 1)} h</b>"] + [
        f"• {esc(k)}: {v:.1f} h" for k, v in sorted(by.items(), key=lambda x: -x[1])]
    if missed:
        lines.append(f"Missed sessions: {missed} (/replan)")
    if not by:
        lines.append("Nothing logged yet. Tell me e.g. “I studied finance for 2 hours”.")
    return "\n".join(lines)
