"""Telegram Canvas commands: /courses /assignments /deadlines /overdue /schedule /exams /syllabus (read, Academics
category) and /canvas_sync /canvas_status (owner only). The bot authorizes the command before calling these.

Replies are built from the local Canvas copy, as Telegram HTML. Grades appear only for the owner in a private chat.
Errors are always readable text; a Canvas problem never breaks the bot.
"""

from __future__ import annotations

from collections import OrderedDict

from app.channels.telegram.format import esc
from app.db.session import SessionLocal
from app.integrations.canvas.academic import Academic, CanvasNotFound
from app.integrations.canvas.syllabus import TOPIC_LABELS, TOPICS
from app.security.rbac import Principal
from app.services.common import user_tz

READ_COMMANDS = ("courses", "assignments", "deadlines", "overdue", "schedule", "exams", "syllabus")
OWNER_COMMANDS = ("canvas_sync", "canvas_status")
HELP_LINE = ("<b>Canvas</b> (read-only)\n/courses · /assignments · /deadlines · /overdue · /schedule · /exams\n"
             "/syllabus &lt;course&gt; [topic]: e.g. /syllabus accounting late policy")
OWNER_HELP_LINE = HELP_LINE + "\n/canvas_sync: refresh from Canvas now · /canvas_status: connection and last sync"
NOT_SET_UP = "Canvas isn't connected yet. The owner can add it in the proto_1 Mac app: Settings → Canvas."
MAX_LINES = 40


def _link(text: str, url: str | None) -> str:
    return f'<a href="{esc(url)}">{esc(text)}</a>' if url else esc(text)


def _footer(ac: Academic) -> str:
    s = ac.synced()
    return f"\n<i>Canvas data from {esc(s['synced_ago'])}.</i>" if s.get("synced") else ""


def _empty(ac: Academic) -> bool:
    return not ac.get_all_courses(include_archived=True)["courses"]


def _assignment_line(a: dict, with_course: bool = True) -> str:
    bits = [f"<b>{_link(a['name'], a.get('url'))}</b>"]
    if with_course and a.get("course"):
        bits.append(esc(a["course"]))
    bits.append(esc(a["due"]) + (f" ({esc(a['due_relative'])})" if a.get("due_relative") else ""))
    if a.get("status_code") not in ("unsubmitted",):
        bits.append(f"<i>{esc(a['status'])}</i>")
    if a.get("score") is not None:
        bits.append(f"score {esc(str(a['score']))}" + (f"/{esc(str(a['points']))}" if a.get("points") else ""))
    if a.get("deadline_changed"):
        bits.append(f"⚠️ deadline changed ({esc(a['deadline_changed'])})")
    return "• " + " — ".join(bits)


def _clip(lines: list[str], total: int) -> list[str]:
    if len(lines) > MAX_LINES:
        return lines[:MAX_LINES] + [f"… and {total - MAX_LINES} more. Ask me in a message for a specific course."]
    return lines


def _topic_from_words(words: str) -> str | None:
    w = words.lower()
    for key, label in TOPIC_LABELS.items():
        if key.replace("_", " ") in w or label.lower() in w:
            return key
    for key, kws in TOPICS.items():
        if any(k.strip() in w for k in kws):
            return key
    return None


def render(name: str, args: list[str], principal: Principal) -> str:
    """HTML reply for one read command (already authorized)."""
    with SessionLocal() as db:
        ac = Academic(db, user_tz(db), include_grades=principal.private)
        if _empty(ac):
            return NOT_SET_UP
        try:
            return _render(ac, name, args)
        except CanvasNotFound as e:
            return esc(str(e))


def _render(ac: Academic, name: str, args: list[str]) -> str:
    if name == "courses":
        rows = ac.get_all_courses()["courses"]
        lines = [f"• <b>{_link(c['name'], c.get('url'))}</b>" + (f" ({esc(c['code'])})" if c.get("code") else "")
                 + (f" — {esc(', '.join(c['instructors']))}" if c.get("instructors") else "") for c in rows]
        return "<b>Your Canvas courses</b>\n" + ("\n".join(lines) or "No active courses.") + _footer(ac)

    if name in ("assignments", "deadlines"):
        days = 7 if name == "assignments" else 14
        if args and args[0].isdigit():
            days = max(1, min(int(args[0]), 60))
        course = " ".join(a for a in args if not a.isdigit()) or None
        up = ac.get_upcoming_assignments(days, course)
        if name == "assignments":
            lines = [_assignment_line(a) for a in up["assignments"]]
            head = f"<b>Assignments due in the next {days} days</b>" + (f" · {esc(course)}" if course else "")
            body = "\n".join(_clip(lines, len(lines))) or "Nothing open is due. 🎉"
        else:
            by_day: OrderedDict[str, list[str]] = OrderedDict()
            for a in up["assignments"]:
                day = a["due"].split(",")[0]
                by_day.setdefault(day, []).append(f"  • {esc(a['course'])}: {_link(a['name'], a.get('url'))} "
                                                  f"— {esc(a['due'].split(', ')[-1])}")
            lines = [f"<b>{esc(d)}</b>\n" + "\n".join(items) for d, items in by_day.items()]
            head = f"<b>Upcoming deadlines ({days} days)</b>"
            body = "\n".join(lines) or "No open deadlines. 🎉"
        extra = (f"\n<i>{up['undated_open_assignments']} open assignment(s) have no due date.</i>"
                 if up.get("undated_open_assignments") else "")
        return f"{head}\n{body}{extra}{_footer(ac)}"

    if name == "overdue":
        rows = ac.get_overdue_assignments()["assignments"]
        lines = [_assignment_line(a) for a in rows]
        return ("<b>Overdue (not submitted)</b>\n" + ("\n".join(_clip(lines, len(lines))) or "Nothing overdue. 👍")
                + "\n<i>Assignments without a due date or handed in on paper are never counted.</i>" + _footer(ac))

    if name == "schedule":
        items = ac.get_upcoming_academic_events(7)["items"]
        lines = [f"• {esc(i['when'])} — {esc(i.get('course') or '')}{': ' if i.get('course') else ''}"
                 f"{_link(i['title'], i.get('url'))}" for i in items]
        classes = ac.get_academic_schedule(7)
        note = f"\n<i>{esc(classes['limitation'])}</i>" if classes.get("limitation") else ""
        return ("<b>Academic schedule, next 7 days</b>\n" + ("\n".join(_clip(lines, len(lines))) or "Nothing scheduled.")
                + note + _footer(ac))

    if name == "exams":
        ex = ac.get_exam_schedule()
        lines = [f"• {esc(e['when'])} — {esc(e.get('course') or '')}: <b>{_link(e['title'], e.get('url'))}</b>"
                 for e in ex["exams"]]
        out = "<b>Upcoming exams</b>\n" + ("\n".join(_clip(lines, len(lines))) or "None found in Canvas.")
        q = ex["quizzes"]
        soon = q.get("next_14_days") or []
        if q["upcoming_total"]:
            out += f"\n\n<b>Quizzes</b>: {q['upcoming_total']} upcoming"
            if soon:
                out += ", next 14 days:\n" + "\n".join(
                    f"• {esc(e['when'])} — {esc(e.get('course') or '')}: {_link(e['title'], e.get('url'))}" for e in soon)
                if q.get("more_in_window"):
                    out += f"\n… and {q['more_in_window']} more"
        if ex.get("also_mentioned_in_syllabuses"):
            out += "\n\n<b>Also mentioned in syllabuses</b> <i>(as written; may be outdated)</i>\n" + "\n".join(
                f"• {esc(m['course'])}: {esc(m['syllabus_line'])}" for m in ex["also_mentioned_in_syllabuses"][:8])
        return out + _footer(ac)

    if name == "syllabus":
        if not args:
            rows = ac.get_all_courses()["courses"]
            avail = []
            for c in rows:
                s = ac.get_course_syllabus(c["course_id"])
                avail.append(f"• {esc(c['name'])}: {esc(s['availability'])}")
            return ("<b>Syllabuses</b>\n" + "\n".join(avail)
                    + "\n\nUse /syllabus &lt;course&gt; [topic], e.g. /syllabus finance grading")
        course, topic_words = _split_course(ac, args)
        topic = _topic_from_words(topic_words) if topic_words else None
        s = ac.get_course_syllabus(course, topic=topic, question=topic_words if topic_words and not topic else None)
        head = f"<b>{esc(s['course'])} — syllabus</b>"
        if "answer_rule" in s and not s.get("availability", "").startswith("available"):
            return f"{head}\n{esc(s['availability'])}"
        link = f"\n<i>Source: {_link('syllabus in Canvas', s.get('source_url'))}</i>"
        if topic:
            t = s[topic]
            if not t.get("found"):
                return f"{head}\n{esc(TOPIC_LABELS[topic])}: not found in this syllabus.{link}"
            parts = [f"<b>{esc(TOPIC_LABELS[topic])}</b>"]
            if topic == "grading" and t.get("distribution"):
                parts += [f"• {esc(r['component'])}: {r['percent']:g}%" for r in t["distribution"]]
                if t.get("distribution_note"):
                    parts.append(f"<i>{esc(t['distribution_note'])}</i>")
            else:
                parts += [esc(x) for x in t["excerpts"][:3]]
            return f"{head}\n" + "\n\n".join(parts) + link
        if topic_words:
            found = s.get("matching_passages") or []
            return (f"{head}\n" + ("\n\n".join(esc(x) for x in found[:3]) if found else
                                   f"Nothing about “{esc(topic_words)}” in this syllabus.") + link)
        ov = s["overview"]
        found = [TOPIC_LABELS[k] for k, v in ov.items() if v["found"]]
        missing = [TOPIC_LABELS[k] for k, v in ov.items() if not v["found"]]
        lines = [head, "Found: " + esc(", ".join(found) or "nothing recognisable")]
        if s.get("grading_distribution"):
            lines.append("Grading: " + esc(", ".join(f"{r['component']} {r['percent']:g}%" for r in s["grading_distribution"])))
        if missing:
            lines.append("<i>Not stated: " + esc(", ".join(missing)) + "</i>")
        lines.append("Ask e.g. /syllabus " + esc(args[0]) + " late policy")
        return "\n".join(lines) + link
    return "Unknown Canvas command."


def _split_course(ac: Academic, args: list[str]) -> tuple[str, str]:
    """'/syllabus financial accounting late policy' → longest leading words that name exactly one course."""
    for n in range(len(args), 0, -1):
        try:
            c = ac.find_course(" ".join(args[:n]))
        except CanvasNotFound:
            continue
        hay = f"{c.name} {c.course_code or ''}".lower()
        if all(w.lower()[:5] in hay for w in args[:n]):  # every word is part of the course name/code
            return str(c.id), " ".join(args[n:])
    ac.find_course(" ".join(args))  # raises a readable "no course matches" error
    return " ".join(args), ""


async def canvas_status(app_state) -> str:
    st = app_state.canvas
    if not st.configured:
        return NOT_SET_UP
    from app.api.canvas import status_dict
    live = await st.check()
    with SessionLocal() as db:
        s = status_dict(st, db)
    last = s["last_sync"] or {}
    ok = s["last_successful_sync"] or {}
    lines = ["<b>Canvas</b>",
             f"Connection: {'✅ connected' if live.get('connected') else '⚠️ ' + esc(live.get('error') or 'not connected')}",
             f"Site: {esc(s['base_url'])}",
             f"Last successful sync: {esc(ok.get('finished_at') or 'never')}",
             f"Last attempt: {esc(last.get('status') or '—')}" + (f" ({esc(last['error'])})" if last.get("error") else ""),
             f"Courses {s['counts']['courses']} · assignments {s['counts']['assignments']} · events "
             f"{s['counts']['events']} · syllabuses {s['counts']['syllabuses']}",
             f"Auto-sync every {s['sync_minutes']} min; syllabuses every {s['syllabus_hours']} h. Read-only."]
    return "\n".join(lines)


async def canvas_sync(app_state) -> str:
    st = app_state.canvas
    if not st.configured:
        return NOT_SET_UP
    r = await st.sync.run(trigger="telegram")
    if r["status"] in ("already_running",):
        return "A Canvas sync is already running."
    if r["status"] == "error":
        return "⚠️ Canvas sync failed: " + esc(r["error"] or "unknown error")
    msg = (f"✅ Canvas synced: {r['courses']} courses, {r['assignments']} assignments, {r['events']} events"
           + (f", {r['syllabuses']} syllabuses" if r["syllabuses"] else "") + ".")
    if r["new_assignments"]:
        msg += f"\nNew assignments: {r['new_assignments']}."
    for ch in r["deadline_changes"][:10]:
        msg += f"\n⚠️ Deadline changed: {esc(ch['name'])}"
    if r["status"] == "partial":
        msg += "\n⚠️ Some parts couldn't be read: " + esc(r["error"] or "")
    return msg
