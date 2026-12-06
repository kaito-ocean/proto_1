"""Read functions over the local Canvas copy: what the assistant tools, the REST API and Telegram commands use.

All answers come from data Canvas sent at the last sync (`synced` tells when). Each item carries the course name,
a ready-to-quote local `when` text and Canvas's link, so answers name the course and date and can be checked.
Grades and scores are included only when `include_grades=True` (the owner in a private chat or the Mac app).

Submission status rules (only as far as Canvas says):
- excused → excused · graded (score/grade present, or workflow graded) → graded
- submitted / pending_review → submitted
- Canvas `missing` flag, or past due + unsubmitted + an online submission type → overdue
- no due date → no_due_date (never overdue) · on paper / no submission in Canvas → not_submitted_online
- not yet due and unsubmitted → unsubmitted · Canvas sent no submission info → unknown
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CanvasAssignment, CanvasCalendarEvent, CanvasCourse, CanvasSyllabus, CanvasSyncRun, utcnow
from app.integrations.canvas import syllabus as syl
from app.services.common import day_bounds, local_today

OFFLINE_TYPES = {"none", "on_paper", "not_graded", "external_tool"}
EXAM_KINDS = {"exam", "quiz"}
STATUS_TEXT = {
    "graded": "graded", "submitted": "submitted", "excused": "excused", "overdue": "overdue (not submitted)",
    "unsubmitted": "not submitted yet", "no_due_date": "no due date", "unknown": "status not available",
    "not_submitted_online": "not submitted through Canvas (on paper / in class / external tool)",
}


class CanvasNotFound(LookupError):
    pass


def submission_status(a: CanvasAssignment, now: datetime | None = None) -> str:
    now = now or utcnow()
    types = set(a.submission_types or [])
    if a.excused:
        return "excused"
    if a.workflow_state == "graded" or a.score is not None or (a.grade not in (None, "")):
        return "graded"
    if a.workflow_state in ("submitted", "pending_review") or a.submitted_at is not None:
        return "submitted"
    if types and types <= OFFLINE_TYPES:
        return "not_submitted_online"
    if a.missing:
        return "overdue"
    if a.due_at is None:
        return "no_due_date" if a.workflow_state is not None else "unknown"
    if a.workflow_state is None:
        return "unknown"
    return "overdue" if a.due_at < now else "unsubmitted"


def _zone(name: str | None, fallback: ZoneInfo) -> ZoneInfo:
    if not name:
        return fallback
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return fallback


def _strip(text: str | None, limit: int) -> str | None:
    if not text:
        return None
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


class Academic:
    def __init__(self, db: Session, tz: ZoneInfo, include_grades: bool = True, now: datetime | None = None):
        self.db, self.tz, self.include_grades = db, tz, include_grades
        self.now = now or utcnow()

    # ---------- formatting ----------

    def when(self, dt: datetime | None, course: CanvasCourse | None = None) -> str | None:
        """Local text like 'Tue Dec 2, 23:59'. Uses the user's zone; adds the course's zone if it differs."""
        if dt is None:
            return None
        local = dt.astimezone(self.tz)
        text = local.strftime("%a %b %-d, %H:%M")
        cz = _zone(course.time_zone if course else None, self.tz)
        if course and course.time_zone and cz.key != getattr(self.tz, "key", None):
            other = dt.astimezone(cz)
            if other.utcoffset() != local.utcoffset():
                city = cz.key.split("/")[-1].replace("_", " ")
                text += f" ({other:%H:%M} {city} time)" if other.date() == local.date() else \
                    f" ({other:%a %H:%M} {city} time)"
        return text

    def relative(self, dt: datetime | None) -> str | None:
        if dt is None:
            return None
        days = (dt.astimezone(self.tz).date() - local_today(self.tz)).days
        hours = (dt - self.now).total_seconds() / 3600
        if dt < self.now:
            return "today (passed)" if days == 0 else (f"{-days} day{'s' if days != -1 else ''} ago")
        if days == 0:
            return f"today, in {max(1, round(hours))} h" if hours >= 1 else "within the hour"
        if days == 1:
            return "tomorrow"
        return f"in {days} days"

    def synced(self) -> dict:
        last = self.db.scalar(select(CanvasSyncRun).where(CanvasSyncRun.status.in_(("ok", "partial")))
                              .order_by(CanvasSyncRun.id.desc()).limit(1))
        if last is None or last.finished_at is None:
            return {"synced": None, "note": "Canvas hasn't been synced yet."}
        mins = max(0, int((self.now - last.finished_at).total_seconds() // 60))
        ago = ("just now" if mins < 2 else f"{mins} min ago" if mins < 90 else
               f"{round(mins / 60)} h ago" if mins < 36 * 60 else f"{round(mins / 1440)} days ago")
        return {"synced": self.when(last.finished_at), "synced_ago": ago}

    # ---------- courses ----------

    def _courses(self, include_archived: bool = False) -> list[CanvasCourse]:
        q = select(CanvasCourse).order_by(CanvasCourse.name)
        if not include_archived:
            q = q.where(CanvasCourse.active.is_(True))
        return list(self.db.scalars(q))

    def course_row(self, c: CanvasCourse, detail: bool = False) -> dict:
        out = {"course_id": c.id, "name": c.name, "code": c.course_code, "term": c.term,
               "instructors": [t["name"] for t in c.teachers or []] or None,
               "status": "active" if c.active else "archived (no longer active in Canvas)", "url": c.html_url}
        if detail:
            out.update({"description": _strip(c.description, 1500),
                        "starts": c.start_at.astimezone(self.tz).date().isoformat() if c.start_at else None,
                        "ends": c.end_at.astimezone(self.tz).date().isoformat() if c.end_at else None,
                        "canvas_state": c.workflow_state, "time_zone": c.time_zone})
            if self.include_grades and (c.current_score is not None or c.current_grade):
                out["current_grade"] = {"score_percent": c.current_score, "grade": c.current_grade}
        return {k: v for k, v in out.items() if v is not None}

    def get_all_courses(self, include_archived: bool = False) -> dict:
        rows = self._courses(include_archived)
        return {"courses": [self.course_row(c) for c in rows], "count": len(rows), **self.synced()}

    def find_course(self, ref: str | int | None) -> CanvasCourse:
        """By Canvas id, code or (part of the) name: 'finance', 'ACCT 201', '12345'."""
        courses = self._courses(include_archived=True)
        if ref is None or str(ref).strip() == "":
            raise CanvasNotFound("Which course? " + self._course_list(courses))
        s = str(ref).strip()
        if s.isdigit():
            c = self.db.get(CanvasCourse, int(s))
            if c:
                return c
        low = s.lower()
        exact = [c for c in courses if low in ((c.name or "").lower(), (c.course_code or "").lower())]
        if exact:
            return exact[0]
        words = [w for w in re.findall(r"[a-z0-9]+", low) if w not in {"course", "class", "my", "the"}]
        scored = []
        for c in courses:
            hay = f"{c.name} {c.course_code or ''}".lower()
            tokens = set(re.findall(r"[a-z0-9]+", hay))
            # whole words count double, so "finance" prefers "Corporate Finance" over "Financial Accounting"
            score = sum(2 if w in tokens else 1 for w in words if w[:5] in hay)
            if score:
                scored.append((score, c.active, c))
        scored.sort(key=lambda x: (-x[0], not x[1]))
        if scored and (len(scored) == 1 or scored[0][0] > scored[1][0] or scored[0][1] != scored[1][1]):
            return scored[0][2]
        if len(scored) > 1:
            raise CanvasNotFound(f"'{s}' matches several courses: " + ", ".join(x[2].name for x in scored[:6])
                                 + ". Which one?")
        raise CanvasNotFound(f"No Canvas course matches '{s}'. " + self._course_list(courses))

    @staticmethod
    def _course_list(courses: list[CanvasCourse]) -> str:
        active = [c.name for c in courses if c.active]
        return ("Courses: " + "; ".join(active)) if active else "No Canvas courses are synced."

    def get_course_details(self, course_id: int | str) -> dict:
        c = self.find_course(course_id)
        rows = [a for a in c.assignments if not a.removed and a.published]
        upcoming = sorted((a for a in rows if a.due_at and a.due_at >= self.now), key=lambda a: a.due_at)[:5]
        syllabus = self.db.get(CanvasSyllabus, c.id)
        return {"course": self.course_row(c, detail=True),
                "assignments_total": len(rows),
                "next_deadlines": [self.assignment_row(a, c) for a in upcoming],
                "overdue_count": sum(1 for a in rows if submission_status(a, self.now) == "overdue"),
                "syllabus": self._syllabus_availability(syllabus), **self.synced()}

    # ---------- syllabus ----------

    @staticmethod
    def _syllabus_availability(s: CanvasSyllabus | None) -> str:
        if s is None:
            return "not fetched yet (run a Canvas sync)"
        if s.file_name and not (s.source == "file" and s.text):
            note = f" The syllabus page itself only says: “{s.text[:200]}”." if s.text else ""
            return (f"the syllabus is a file ({s.file_name}, {s.file_content_type or 'unknown type'}) whose text "
                    "couldn't be read (e.g. a scanned PDF or an old .doc file); open it in Canvas." + note)
        if s.text:
            return "available" + (f" (from file {s.file_name})" if s.source == "file" and s.file_name else "")
        if s.file_name:
            return (f"a syllabus file exists ({s.file_name}, {s.file_content_type or 'unknown type'}) but its text "
                    "can't be read by proto_1; open it in Canvas")
        return "no syllabus found in Canvas for this course"

    def get_course_syllabus(self, course_id: int | str, topic: str | None = None, question: str | None = None,
                            full_text: bool = False) -> dict:
        c = self.find_course(course_id)
        s = self.db.get(CanvasSyllabus, c.id)
        base = {"course": c.name, "course_id": c.id, "source": (s.source if s else None),
                "availability": self._syllabus_availability(s),
                "source_url": (s.file_url if s and s.source == "file" and s.file_url else
                               (f"{c.html_url}/assignments/syllabus" if c.html_url else None)),
                "fetched": self.when(s.fetched_at) if s else None}
        if not s or not s.text:
            base["answer_rule"] = "There is no readable syllabus text: say it could not be found. Don't guess."
            return base
        ex = s.extracted or syl.extract(s.text)
        if topic:
            t = ex.get(topic) or {}
            base[topic] = t if t.get("found") else {"found": False, "label": syl.TOPIC_LABELS.get(topic, topic)}
        if question:
            base["matching_passages"] = syl.find(s.text, question)
        if full_text:
            base["text"] = s.text[:12000]
            base["truncated"] = len(s.text) > 12000
        if not topic and not question and not full_text:
            base["overview"] = {k: {"found": v["found"], "first_excerpt": (v["excerpts"] or [None])[0]}
                                for k, v in ex.items() if isinstance(v, dict) and "found" in v}
            base["grading_distribution"] = ex.get("grading", {}).get("distribution")
            base["section_headings"] = ex.get("section_headings")
        base["answer_rule"] = ("Answer only from these syllabus excerpts and name the course. If the answer isn't in "
                               "them, say the syllabus doesn't state it. Never fill gaps from general knowledge.")
        return base

    # ---------- assignments ----------

    def assignment_row(self, a: CanvasAssignment, c: CanvasCourse | None = None, detail: bool = False) -> dict:
        c = c or a.course
        status = submission_status(a, self.now)
        out = {"assignment_id": a.id, "course_id": a.course_id, "course": c.name if c else None, "name": a.name,
               "type": a.kind, "due": self.when(a.due_at, c) or "no due date", "due_relative": self.relative(a.due_at),
               "status": STATUS_TEXT[status], "status_code": status, "points": a.points_possible, "url": a.html_url}
        if a.due_at and a.due_at >= self.now:
            out["days_left"] = round((a.due_at - self.now).total_seconds() / 86400, 1)
        if a.due_changed_at and a.previous_due_at != a.due_at:
            out["deadline_changed"] = f"was {self.when(a.previous_due_at, c) or 'no due date'}"
        if self.include_grades and status == "graded":
            out["score"] = a.score
            out["grade"] = a.grade
        if detail:
            out.update({"description": _strip(a.description_text, 4000),
                        "available_from": self.when(a.unlock_at, c), "available_until": self.when(a.lock_at, c),
                        "submission_types": a.submission_types, "submitted_at": self.when(a.submitted_at, c),
                        "late": a.late, "removed_from_canvas": a.removed or None})
        return {k: v for k, v in out.items() if v is not None}

    def _assignments(self, course_id: int | None = None) -> list[CanvasAssignment]:
        q = (select(CanvasAssignment).join(CanvasCourse)
             .where(CanvasAssignment.removed.is_(False), CanvasAssignment.published.is_(True),
                    CanvasCourse.active.is_(True)))
        if course_id is not None:
            q = q.where(CanvasAssignment.course_id == course_id)
        rows = list(self.db.scalars(q))
        far = datetime.max.replace(tzinfo=self.now.tzinfo)
        return sorted(rows, key=lambda a: (a.due_at is None, a.due_at or far, a.name))

    def get_all_assignments(self, status: str | None = None, limit: int = 200) -> dict:
        rows = [a for a in self._assignments() if status is None or submission_status(a, self.now) == status]
        return {"assignments": [self.assignment_row(a) for a in rows[:limit]], "count": len(rows), **self.synced()}

    def get_course_assignments(self, course_id: int | str) -> dict:
        c = self.find_course(course_id)
        rows = self._assignments(c.id)
        return {"course": c.name, "assignments": [self.assignment_row(a, c) for a in rows], "count": len(rows),
                **self.synced()}

    def get_upcoming_assignments(self, days: int = 7, course: str | int | None = None,
                                 include_submitted: bool = False) -> dict:
        until = self.now + timedelta(days=days)
        cid = self.find_course(course).id if course not in (None, "") else None
        rows = [a for a in self._assignments(cid) if a.due_at and self.now <= a.due_at <= until
                and (include_submitted or submission_status(a, self.now) not in ("submitted", "graded", "excused"))]
        by_course: dict[str, int] = {}
        for a in rows:
            by_course[a.course.name] = by_course.get(a.course.name, 0) + 1
        no_date = sum(1 for a in self._assignments(cid) if a.due_at is None
                      and submission_status(a, self.now) in ("no_due_date", "unknown"))
        return {"window": f"next {days} days", "assignments": [self.assignment_row(a) for a in rows],
                "count": len(rows), "per_course": dict(sorted(by_course.items(), key=lambda x: -x[1])),
                **({"undated_open_assignments": no_date} if no_date else {}),
                **({"note": "Already submitted work is left out."} if not include_submitted else {}),
                **self.synced()}

    def get_overdue_assignments(self) -> dict:
        rows = [a for a in self._assignments() if submission_status(a, self.now) == "overdue"]
        return {"assignments": [self.assignment_row(a) for a in rows], "count": len(rows),
                "rule": "Overdue = Canvas marks it missing, or its due date passed with no submission. Assignments "
                        "without a due date or submitted on paper are never counted as overdue.", **self.synced()}

    def _assignment(self, assignment_id: int, course_id: int | None = None) -> CanvasAssignment:
        a = self.db.get(CanvasAssignment, int(assignment_id))
        if a is None or (course_id is not None and a.course_id != int(course_id)):
            raise CanvasNotFound(f"No Canvas assignment {assignment_id}"
                                 + (f" in course {course_id}" if course_id else "") + ". Look it up first.")
        return a

    def find_assignment(self, name: str, course: str | int | None = None) -> list[CanvasAssignment]:
        cid = self.find_course(course).id if course not in (None, "") else None
        words = [w for w in re.findall(r"[a-z0-9]+", (name or "").lower()) if len(w) >= 2]
        scored = []
        for a in self._assignments(cid):
            hay = a.name.lower()
            score = sum(1 for w in words if w[:5] in hay)
            if score:
                scored.append((score, a))
        scored.sort(key=lambda x: -x[0])
        return [a for s, a in scored if s == scored[0][0]][:5] if scored else []

    def get_assignment_details(self, assignment_id: int, course_id: int | None = None) -> dict:
        a = self._assignment(assignment_id, course_id)
        return {"assignment": self.assignment_row(a, detail=True), **self.synced()}

    def get_assignment_submission_status(self, assignment_id: int, course_id: int | None = None) -> dict:
        a = self._assignment(assignment_id, course_id)
        row = self.assignment_row(a)
        return {"assignment": a.name, "course": a.course.name, "status": row["status"],
                "status_code": row["status_code"], "due": row["due"], "submitted_at": self.when(a.submitted_at),
                "late": a.late, "missing": a.missing,
                **({"score": a.score, "grade": a.grade} if self.include_grades and row["status_code"] == "graded"
                   else {}), **self.synced()}

    # ---------- calendar ----------

    def _event_row(self, e: CanvasCalendarEvent) -> dict:
        c = self.db.get(CanvasCourse, e.course_id) if e.course_id else None
        if e.all_day and e.all_day_date:
            when = f"{date.fromisoformat(e.all_day_date):%a %b %-d} (all day)"
        else:
            when = self.when(e.start_at, c)
            if e.end_at and e.start_at and e.end_at > e.start_at:
                when += f"–{e.end_at.astimezone(self.tz):%H:%M}"
        out = {"title": e.title, "type": e.kind, "course": c.name if c else ("personal" if e.context_code.startswith(
            "user_") else None), "when": when, "relative": self.relative(e.start_at), "location": e.location,
               "url": e.html_url, "source": "Canvas calendar"}
        return {k: v for k, v in out.items() if v is not None}

    def _events(self, start: datetime, end: datetime) -> list[CanvasCalendarEvent]:
        q = (select(CanvasCalendarEvent).where(CanvasCalendarEvent.removed.is_(False),
                                               CanvasCalendarEvent.start_at >= start, CanvasCalendarEvent.start_at < end)
             .order_by(CanvasCalendarEvent.start_at))
        return [e for e in self.db.scalars(q)
                if e.course_id is None or (self.db.get(CanvasCourse, e.course_id) or CanvasCourse(active=False)).active]

    def get_canvas_calendar(self, start_date: date, end_date: date, include_deadlines: bool = True) -> dict:
        """Events and (optionally) assignment deadlines from start_date to end_date inclusive, in time order."""
        start, _ = day_bounds(start_date, self.tz)
        _, end = day_bounds(end_date, self.tz)
        items = [(e.start_at, self._event_row(e)) for e in self._events(start, end)]
        if include_deadlines:
            for a in self._assignments():
                if a.due_at and start <= a.due_at < end:
                    r = self.assignment_row(a)
                    items.append((a.due_at, {"title": f"Due: {a.name}", "type": f"{a.kind} deadline",
                                             "course": r["course"], "when": r["due"], "relative": r.get("due_relative"),
                                             "status": r["status"], "url": a.html_url, "source": "Canvas assignment"}))
        items.sort(key=lambda x: x[0])
        return {"from": start_date.isoformat(), "to": end_date.isoformat(), "items": [i for _, i in items],
                "count": len(items), **self.synced()}

    def get_upcoming_academic_events(self, days: int = 7) -> dict:
        today = local_today(self.tz)
        return self.get_canvas_calendar(today, today + timedelta(days=max(0, days - 1)))

    def get_academic_events_today(self) -> dict:
        today = local_today(self.tz)
        return self.get_canvas_calendar(today, today)

    def get_exam_schedule(self, quiz_days: int = 14) -> dict:
        """Exams first (all upcoming); quizzes only as a count plus the next few, so weekly quizzes don't bury them."""
        start = self.now - timedelta(hours=12)
        far = start + timedelta(days=366)
        items = [(e.start_at, e.kind, self._event_row(e)) for e in self._events(start, far) if e.kind in EXAM_KINDS]
        for a in self._assignments():
            if a.kind in EXAM_KINDS and a.due_at and a.due_at >= start:
                r = self.assignment_row(a)
                items.append((a.due_at, a.kind, {"title": a.name, "type": a.kind, "course": r["course"],
                                                 "when": r["due"], "relative": r.get("due_relative"), "url": a.html_url,
                                                 "source": "Canvas assignment/quiz"}))
        items.sort(key=lambda x: x[0])
        exams = [r for _, k, r in items if k == "exam"]
        quiz_until = self.now + timedelta(days=quiz_days)
        quizzes = [r for t, k, r in items if k == "quiz"]
        soon = [r for t, k, r in items if k == "quiz" and t <= quiz_until]
        from_syllabus = []
        for s in self.db.scalars(select(CanvasSyllabus)):
            c = self.db.get(CanvasCourse, s.course_id)
            for m in ((s.extracted or {}).get("exams") or {}).get("dated_mentions") or []:
                if c and c.active:
                    from_syllabus.append({"course": c.name, "syllabus_line": m["line"]})
        return {"exams": exams, "count": len(exams),
                "quizzes": {"upcoming_total": len(quizzes), f"next_{quiz_days}_days": soon[:8],
                            **({"more_in_window": len(soon) - 8} if len(soon) > 8 else {})},
                "detected_by": "titles containing exam/midterm/final (exams) or quiz, and Canvas quizzes",
                **({"also_mentioned_in_syllabuses": from_syllabus[:20],
                    "syllabus_note": "Dates as written in the syllabus; they may have changed. Canvas items above are "
                                     "more current."} if from_syllabus else {}),
                **self.synced()}

    def get_academic_schedule(self, days: int = 14) -> dict:
        """Class meetings, only as far as Canvas publishes them (repeating or class-like calendar events)."""
        start = self.now - timedelta(hours=2)
        rows = [e for e in self._events(start, start + timedelta(days=days)) if e.kind == "class"]
        out = {"class_meetings": [self._event_row(e) for e in rows], "count": len(rows), **self.synced()}
        if not rows:
            out["limitation"] = ("Canvas has no published class meeting times for your courses (many schools don't "
                                 "put timetables in Canvas). proto_1 won't guess a timetable. You can add class times "
                                 "to courses on proto_1's School screen.")
        return out

    # ---------- workload (for calendar analysis) ----------

    def deadlines_by_day(self, start_date: date, days: int) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        start, _ = day_bounds(start_date, self.tz)
        end = start + timedelta(days=days)
        for a in self._assignments():
            if a.due_at and start <= a.due_at < end and submission_status(a, self.now) not in (
                    "submitted", "graded", "excused"):
                day = a.due_at.astimezone(self.tz).date().isoformat()
                out.setdefault(day, []).append(self.assignment_row(a))
        for e in self._events(start, end):
            if e.kind in EXAM_KINDS:
                day = (e.all_day_date or e.start_at.astimezone(self.tz).date().isoformat())
                out.setdefault(day, []).append(self._event_row(e))
        return out

    def timed_events(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime, str]]:
        """Canvas events with real times (classes, exams) as busy intervals."""
        return [(e.start_at, e.end_at, e.title) for e in self._events(start, end)
                if not e.all_day and e.start_at and e.end_at and e.end_at > e.start_at]
