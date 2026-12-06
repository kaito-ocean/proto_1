"""Telegram academic commands. Each module registers (permission, category, handler) in HANDLERS; the bot
authorizes the command first, then calls handler(app_state, principal, args) -> HTML text."""

from __future__ import annotations

import re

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
        "\n<i>proto_1 doesn't pick one: check with your instructor.</i>"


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


# ---------- Phase 5: materials, study, flashcards, quizzes ----------

MEDIA_KEYS = ("document", "photo", "audio", "voice", "video", "video_note")
_CATEGORY_WORDS = {"slides": "slides", "slide": "slides", "presentation": "slides", "lecture": "lecture_notes",
                   "notes": "lecture_notes", "textbook": "textbook", "chapter": "textbook", "book": "textbook",
                   "homework": "homework", "assignment": "homework", "syllabus": "syllabus", "review": "exam_review",
                   "guide": "study_guide", "paper": "paper", "article": "paper"}


def _caption_course_and_category(db, caption: str):
    course, category = None, "notes"
    words = caption.lower().split()
    for w in words:
        if w.strip(".,") in _CATEGORY_WORDS:
            category = _CATEGORY_WORDS[w.strip(".,")]
            break
    leftover = " ".join(w for w in words if w.strip(".,") not in _CATEGORY_WORDS)
    if leftover.strip():
        try:
            course = actx.find_course(db, leftover)
        except actx.CourseNotFound:
            course = None
    return course, category


async def handle_upload(app_state, p, msg: dict, client) -> str:
    from app.academic import documents
    caption = (msg.get("caption") or "").strip()
    if msg.get("audio") or msg.get("voice") or msg.get("video") or msg.get("video_note"):
        media = msg.get("audio") or msg.get("voice") or msg.get("video") or msg.get("video_note")
        data, path = await client.download(media["file_id"])
        name = media.get("file_name") or f"recording_{msg.get('message_id', 0)}{_ext(path, '.ogg')}"
        from app.academic import lectures
        with SessionLocal() as db:
            course, _ = _caption_course_and_category(db, caption)
            lec, created = lectures.add_lecture(db, data, name, course_id=course.id if course else None,
                                                title=caption or None)
            where = f" for {esc(course.name)}" if course else ""
        return (f"🎙 Saved the recording{where}. I'll transcribe it in the background and tell you when the summary "
                f"is ready." if created else "I already have this recording.")
    if msg.get("photo"):
        best = max(msg["photo"], key=lambda x: x.get("file_size") or 0)
        data, path = await client.download(best["file_id"])
        name = f"photo_{msg.get('message_id', 0)}{_ext(path, '.jpg')}"
    else:
        d = msg["document"]
        data, path = await client.download(d["file_id"])
        name = d.get("file_name") or f"file{_ext(path, '')}"
    with SessionLocal() as db:
        course, category = _caption_course_and_category(db, caption)
        try:
            doc, created = documents.add_document(db, data, name, course_id=course.id if course else None,
                                                  category=category, source="telegram")
        except documents.DocumentError as e:
            return esc(str(e))
        where = f" to {esc(course.name)}" if course else " (no course: add one in the caption next time, e.g. “finance slides”)"
    if not created:
        return f"I already have this file: <b>{esc(doc.title)}</b>."
    return f"📄 Saved <b>{esc(doc.title)}</b>{where} as {esc(category.replace('_', ' '))}. Reading it now; ask me about it in a minute."


def _ext(path: str, default: str) -> str:
    import os
    e = os.path.splitext(path or "")[1]
    return e if e else default


@command("academic_files", help_text=" [course]: your study materials")
async def academic_files(app_state, p, args) -> str:
    from sqlalchemy import select
    from app.academic import documents
    from app.db.models import AcademicDocument
    with SessionLocal() as db:
        q = select(AcademicDocument).order_by(AcademicDocument.created_at.desc())
        if args:
            try:
                q = q.where(AcademicDocument.course_id == actx.find_course(db, " ".join(args)).id)
            except actx.CourseNotFound as e:
                return esc(str(e))
        rows = [documents.doc_out(d) for d in db.scalars(q.limit(30))]
    if not rows:
        return "No study materials yet. Send me a PDF, slides or a photo of your notes (caption: the course)."
    return "<b>Study materials</b>\n" + "\n".join(
        f"• {esc(r['title'])} — {esc(r.get('course') or 'no course')}, {esc(r['category'].replace('_', ' '))}"
        + ("" if r["status"] == "indexed" else f" <i>({esc(r['status'])})</i>") for r in rows)


@command("search_materials", help_text=" &lt;words&gt;: find passages in your materials")
async def search_materials_cmd(app_state, p, args) -> str:
    from app.academic import retrieval
    if not args:
        return "What should I look for? e.g. /search_materials capital budgeting"
    with SessionLocal() as db:
        hits = await retrieval.search(db, " ".join(args), k=6)
    if not hits:
        return "Nothing found in your materials."
    return "<b>Found</b>\n" + "\n\n".join(f"<b>{esc(h.citation())}</b>\n{esc(h.text[:300])}…" for h in hits)


@command("study", help_text=" &lt;question&gt;: ask about your materials")
async def study_cmd(app_state, p, args):
    return {"chat": "Using my course materials: " + " ".join(args)} if args else "Ask a question, e.g. /study what is NPV?"


@command("explain", help_text=" &lt;topic&gt;: explain from your materials")
async def explain_cmd(app_state, p, args):
    return {"chat": "Explain from my course materials, step by step: " + " ".join(args)} if args else \
        "What should I explain? e.g. /explain bond valuation"


@command("summarize", help_text=" &lt;document or topic&gt;: a summary with sources")
async def summarize_cmd(app_state, p, args):
    return {"chat": "Summarize from my materials: " + " ".join(args)} if args else \
        "What should I summarize? e.g. /summarize lecture 3 slides"


@command("flashcards", perm=Perm.OWNER_WRITE, category=None, help_text=" &lt;topic&gt;: make 10 flashcards")
async def flashcards_cmd(app_state, p, args) -> str:
    from app.academic import study
    from app.academic.llm import ModelUnavailable
    if not args:
        return "About what? e.g. /flashcards capital budgeting"
    topic = " ".join(args)
    with SessionLocal() as db:
        try:
            r = await study.generate_cards(db, query=topic, count=10)
        except (LookupError, ModelUnavailable) as e:
            return esc(str(e))
    return (f"🃏 Made {r['created']} flashcards in “{esc(r['deck'])}”" +
            (f" ({r['skipped_duplicates']} duplicates skipped)" if r["skipped_duplicates"] else "") +
            ". Review them with /review.")


def _card_view(card, reveal: bool):
    from app.academic import study
    c = study.card_out(card)
    text = f"🃏 <b>{esc(c['front'])}</b>"
    if c.get("choices"):
        text += "\n" + "\n".join(f"{'ABCD'[i]}. {esc(x)}" for i, x in enumerate(c["choices"][:4]))
    if reveal:
        text += f"\n\n<b>Answer:</b> {esc(c['back'])}\n<i>{esc(c.get('source') or '')}</i>"
        buttons = [[{"text": "Again", "callback_data": f"fc:{card.id}:g:1"},
                    {"text": "Hard", "callback_data": f"fc:{card.id}:g:3"},
                    {"text": "Good", "callback_data": f"fc:{card.id}:g:4"},
                    {"text": "Easy", "callback_data": f"fc:{card.id}:g:5"}]]
    else:
        buttons = [[{"text": "Show answer", "callback_data": f"fc:{card.id}:show"}]]
    return text, buttons


def _next_card(db, course_id=None):
    from app.academic import study
    due = study.due_cards(db, course_id, limit=1)
    return due[0] if due else None


@command("review", help_text=" [course]: review flashcards that are due")
async def review_cmd(app_state, p, args):
    with SessionLocal() as db:
        cid = None
        if args:
            try:
                cid = actx.find_course(db, " ".join(args)).id
            except actx.CourseNotFound as e:
                return esc(str(e))
        card = _next_card(db, cid)
        if card is None:
            return "No flashcards are due. 🎉"
        return _card_view(card, reveal=False)


def flashcard_callback(data: str):
    """fc:<id>:show → reveal; fc:<id>:g:<grade> → record, then the next due card."""
    from app.academic import study
    from app.db.models import Flashcard
    parts = data.split(":")
    cid = int(parts[1])
    with SessionLocal() as db:
        card = db.get(Flashcard, cid)
        if card is None:
            return "That card no longer exists.", None
        if parts[2] == "show":
            return _card_view(card, reveal=True)
        r = study.review(db, cid, int(parts[3]))
        nxt = _next_card(db, card.course_id)
        done = f"✓ Next review in {r['next_review_in_days']:g} day(s)."
        if nxt is None:
            return done + "\nAll due cards reviewed. 🎉", None
        text, buttons = _card_view(nxt, reveal=False)
        return done + "\n\n" + text, buttons


@command("quiz", perm=Perm.OWNER_WRITE, category=None, help_text=" &lt;topic&gt;: a 5-question practice quiz")
async def quiz_cmd(app_state, p, args) -> str:
    from app.academic import study
    from app.academic.llm import ModelUnavailable
    if not args:
        return "On what? e.g. /quiz time value of money"
    with SessionLocal() as db:
        try:
            q = await study.generate_quiz(db, query=" ".join(args), count=5)
        except (LookupError, ModelUnavailable) as e:
            return esc(str(e))
    lines = [f"<b>{esc(q['title'])}</b> (quiz {q['quiz_id']})", f"<i>{esc(q['label'])}</i>"]
    for x in q["questions"]:
        lines.append(f"\n{x['n']}. {esc(x['q'])}")
        for i, c in enumerate(x.get("choices") or []):
            lines.append(f"   {'ABCD'[i]}. {esc(c)}")
    lines.append("\nReply with your answers, e.g. “quiz answers: 1 B, 2 true, 3 …”, and I'll grade them.")
    return "\n".join(lines)


# ---------- Phase 6: grades ----------

@command("grades", perm=Perm.OWNER_READ, category=None, help_text=" [course]: current grades")
async def grades_cmd(app_state, p, args) -> str:
    from app.academic import grades as gr
    with SessionLocal() as db:
        courses = [actx.find_course(db, " ".join(args))] if args else actx.courses(db)
        rows = [gr.course_grade(db, c) for c in courses]
    lines = ["<b>Grades</b>"]
    for g in rows:
        official = g.get("canvas_current_score")
        if official:
            lines.append(f"• <b>{esc(g['course'])}</b>: {official['percent']:g}% {esc(official.get('grade') or '')} "
                         f"<i>(Canvas)</i>")
        elif g.get("current_percent") is not None:
            lines.append(f"• <b>{esc(g['course'])}</b>: {g['current_percent']:g}% ({esc(g['current_letter'])}) "
                         f"<i>(proto_1, weighted)</i>")
        elif g.get("points_percent") is not None:
            lines.append(f"• <b>{esc(g['course'])}</b>: {g['points_percent']:g}% <i>(points only; weights unknown)</i>")
        else:
            lines.append(f"• <b>{esc(g['course'])}</b>: no grades yet")
    return "\n".join(lines)


@command("gpa", perm=Perm.OWNER_READ, category=None, help_text=": projected GPA")
async def gpa_cmd(app_state, p, args) -> str:
    from app.academic import grades as gr
    with SessionLocal() as db:
        g = gr.gpa(db)
    sem = g["this_semester"]
    lines = [f"<b>Projected GPA this semester: {sem['projected_gpa'] if sem['projected_gpa'] is not None else '—'}</b>"]
    lines += [f"• {esc(r['course'])}: {esc(r['letter'])} ({r['credits']:g} cr)" for r in sem["courses"]]
    if g["projected_cumulative_gpa"] is not None:
        lines.append(f"Projected cumulative: {g['projected_cumulative_gpa']}")
    if g["left_out"]:
        lines.append("<i>Left out: " + esc("; ".join(g["left_out"])) + "</i>")
    lines.append("<i>Projection, not an official GPA.</i>")
    return "\n".join(lines)


@command("grade_predictor", perm=Perm.OWNER_READ, category=None,
         help_text=" &lt;course&gt; &lt;target&gt; [item]: score needed, e.g. finance A final")
async def grade_predictor_cmd(app_state, p, args) -> str:
    from app.academic import grades as gr
    if len(args) < 2:
        return "Usage: /grade_predictor finance A final"
    item = "Final"
    if len(args) >= 3 and not re.match(r"^[A-Fa-f][+-]?$|^\d", args[-1]):
        item = args[-1]
        args = args[:-1]
    target, course = args[-1], " ".join(args[:-1])
    with SessionLocal() as db:
        try:
            r = gr.required_score(db, actx.find_course(db, course), target, item)
        except (gr.NeedInfo, actx.CourseNotFound) as e:
            return esc(str(e))
    return (f"<b>{esc(r['course'])} → {esc(r['target'])}</b>\n{esc(r['verdict'])}\n<i>{esc(r['formula'])}</i>"
            + ("\n" + "\n".join("• " + esc(x) for x in r["assumptions"]) if r["assumptions"] else ""))


# ---------- Phase 7: lectures ----------

@command("lecture_upload", perm=Perm.OWNER_WRITE, category=None, help_text=": how to send a lecture recording")
async def lecture_upload_cmd(app_state, p, args) -> str:
    return ("Send the recording as an audio file or voice message (up to 20 MB here; bigger files in the proto_1 app), "
            "with the course as caption, e.g. “finance lecture 5”. I transcribe it on your Mac and send the summary. "
            "Only record lectures you're allowed to record.")


@command("transcribe", help_text=": transcription progress")
async def transcribe_cmd(app_state, p, args) -> str:
    from sqlalchemy import select
    from app.academic import lectures
    from app.db.models import Lecture
    with SessionLocal() as db:
        rows = list(db.scalars(select(Lecture).order_by(Lecture.id.desc()).limit(8)))
        out = [lectures.lecture_out(x) for x in rows]
    if not out:
        return "No recordings yet. /lecture_upload explains how."
    return "<b>Lectures</b>\n" + "\n".join(
        f"• {esc(x['title'])} — {esc(x['status'])}" + (f" {x['progress_percent']}%" if x["status"] not in
                                                      ("done", "failed") else "") + (f" ({esc(x['length'])})" if x.get("length") else "")
        for x in out)


@command("lecture_summary", help_text=" [course or title]: the latest lecture's notes")
async def lecture_summary_cmd(app_state, p, args) -> str:
    from app.academic import lectures
    with SessionLocal() as db:
        course_id = None
        ref = " ".join(args) or None
        if ref:
            try:
                course_id = actx.find_course(db, ref).id
                ref = None
            except actx.CourseNotFound:
                pass
        try:
            x = lectures.find_lecture(db, ref, course_id)
        except LookupError as e:
            return esc(str(e))
        if x.status != "done":
            return f"“{esc(x.title)}” is still {esc(x.status)} ({round(100 * (x.progress or 0))}%)."
        return f"<b>{esc(x.title)}</b>\n" + md_to_html(x.summary or "No summary.")


@command("lecture_search", help_text=" &lt;words&gt;: find it in your lectures")
async def lecture_search_cmd(app_state, p, args) -> str:
    from app.academic import retrieval
    if not args:
        return "What should I look for? e.g. /lecture_search final exam"
    with SessionLocal() as db:
        hits = await retrieval.search(db, " ".join(args), category="transcript", k=5)
    if not hits:
        return "Nothing found in your lecture transcripts."
    return "<b>In your lectures</b>\n" + "\n\n".join(f"<b>{esc(h.citation())}</b>\n{esc(h.text[:300])}…"
                                                       for h in hits)


# ---------- Phase 8: reports & settings ----------

@command("report", perm=Perm.OWNER_READ, category=None, help_text=" [daily|weekly|monthly]: academic report")
async def report_cmd(app_state, p, args) -> str:
    from app.academic import analytics as an
    kind = (args[0].lower() if args else "weekly")
    if kind not in ("daily", "weekly", "monthly"):
        return "Use /report daily, /report weekly or /report monthly."
    with SessionLocal() as db:
        tz = user_tz(db)
        if kind == "daily":
            return await academic_today(app_state, p, [])
        r = (an.weekly if kind == "weekly" else an.monthly)(db, tz)
    return f"<b>Your academic {'week' if kind == 'weekly' else 'month'}</b>\n" + md_to_html(an.report_text(kind, r))


@command("academic_settings", perm=Perm.OWNER_ADMIN, category=None, help_text=": study and reminder settings")
async def academic_settings_cmd(app_state, p, args) -> str:
    from app.academic import settings as acad
    with SessionLocal() as db:
        s = acad.get(db)
    w = s.weights
    return ("<b>Academic settings</b>\n"
            f"Study sessions: {s.session_minutes} min + {s.break_minutes} min break, up to {s.max_study_hours_per_day:g} h/day\n"
            f"Reminders: {', '.join(str(d) for d in s.reminder_days)} days before deadlines/exams\n"
            f"Priority weights: deadline {w.deadline:g}, grade weight {w.weight:g}, effort {w.effort:g}, "
            f"difficulty {w.difficulty:g}, progress {w.progress:g}, course {w.course:g}\n"
            f"Reports: weekly {'on' if s.weekly_report else 'off'}, monthly {'on' if s.monthly_report else 'off'}\n"
            f"Models: {esc(s.embed_model)} (search), Whisper {esc(s.whisper_model)}\n"
            "Change them in the app (Settings → Academics) or just tell me, e.g. “make study sessions 45 minutes”.")
