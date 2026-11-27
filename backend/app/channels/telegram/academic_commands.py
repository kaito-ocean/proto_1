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
