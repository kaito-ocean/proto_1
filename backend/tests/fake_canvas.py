"""A fake Canvas LMS (/api/v1) for tests: paginated lists, Bearer auth, rate limiting, per-course failures.

Only GET is implemented; any other method fails the test (proto_1 must never write to Canvas).
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx

BASE = "https://school.instructure.com"
TOKEN = "7~" + "a" * 64


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


SYLLABUS_HTML = """
<h2>Course Objectives</h2><p>Students will be able to read financial statements.</p>
<h2>Grading</h2>
<table><tr><td>Exams</td><td>40%</td></tr><tr><td>Homework</td><td>25%</td></tr>
<tr><td>Project</td><td>20%</td></tr><tr><td>Participation</td><td>15%</td></tr></table>
<h2>Exams</h2><p>Midterm exam: October 15 in class. Final exam: December 12, 9:00 AM.</p>
<h2>Late Policy</h2><p>Late work loses 10% per day, up to 3 days. After that it receives a zero.</p>
<h2>Required Textbook</h2><p>Financial Accounting, 11th edition (Kimmel).</p>
<h2>Instructor</h2><p>Dr. Lee, office hours Tue 2-4 PM, lee@school.edu</p>
"""


def make_pdf(lines: list[str]) -> bytes:
    """A small valid one-page PDF with real text (so pypdf can extract it)."""
    content = "BT /F1 11 Tf 50 760 Td 14 TL " + " ".join(
        "(" + l.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


def make_docx(paragraphs: list[str]) -> bytes:
    import io, zipfile
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


PDF_SYLLABUS = ["MKT 100 Syllabus", "Grading:", "Exams 50%", "Campaign project 30%", "Quizzes 20%",
                "Attendance: more than 3 unexcused absences lower your grade by one letter."]


class FakeCanvas:
    def __init__(self, now: datetime | None = None):
        self.now = now or datetime.now(timezone.utc)
        self.token = TOKEN
        self.calls: list[tuple[str, str, dict]] = []
        self.rate_limit_next = 0          # answer this many requests with 403 Rate Limit Exceeded
        self.fail_assignments_for: set[int] = set()  # these courses answer 403 for assignments
        self.down = False                  # every request → 503
        n = self.now
        self.courses = [
            {"id": 101, "name": "Corporate Finance", "course_code": "FIN 301", "workflow_state": "available",
             "time_zone": "America/New_York", "term": {"name": "Fall 2026"},
             "teachers": [{"id": 9, "display_name": "Prof. Ada Smith"}],
             "public_description": "<p>Valuation and capital budgeting.</p>",
             "enrollments": [{"type": "student", "computed_current_score": 91.5, "computed_current_grade": "A-"}],
             "start_at": iso(n - timedelta(days=60)), "end_at": iso(n + timedelta(days=40))},
            {"id": 102, "name": "Financial Accounting", "course_code": "ACCT 201", "workflow_state": "available",
             "term": {"name": "Fall 2026"}, "teachers": [{"id": 8, "display_name": "Dr. Lee"}],
             "enrollments": [{"type": "student"}]},
            {"id": 103, "name": "Marketing Basics", "course_code": "MKT 100", "workflow_state": "available",
             "term": {"name": "Fall 2026"}, "teachers": []},
        ]
        self.syllabus = {101: "", 102: SYLLABUS_HTML, 103: '<p>See <a href="/courses/103/files/555">syllabus</a></p>'}
        self.files = {555: {"id": 555, "display_name": "MKT100 Syllabus.pdf", "content-type": "application/pdf",
                            "url": f"{BASE}/files/555/download?verifier=x"}}
        self.file_bytes = {555: make_pdf(PDF_SYLLABUS)}
        # 120 assignments in course 101 → pagination with per_page=100 gives two pages
        self.assignments: dict[int, list[dict]] = {101: [], 102: [], 103: []}
        for i in range(120):
            self.assignments[101].append({"id": 1000 + i, "name": f"Reading quiz {i}", "due_at": iso(n + timedelta(days=30 + i)),
                                          "submission_types": ["online_quiz"], "is_quiz_assignment": True,
                                          "points_possible": 5, "published": True,
                                          "html_url": f"{BASE}/courses/101/assignments/{1000 + i}",
                                          "submission": {"workflow_state": "unsubmitted"}})
        self.assignments[101] += [
            {"id": 1, "name": "Problem Set 3", "due_at": iso(n + timedelta(days=2)), "points_possible": 20,
             "submission_types": ["online_upload"], "description": "<p>Chapter 5, problems 1-10.</p>",
             "html_url": f"{BASE}/courses/101/assignments/1", "published": True,
             "submission": {"workflow_state": "unsubmitted"}},
            {"id": 2, "name": "Problem Set 2", "due_at": iso(n - timedelta(days=3)), "points_possible": 20,
             "submission_types": ["online_upload"], "html_url": f"{BASE}/courses/101/assignments/2", "published": True,
             "submission": {"workflow_state": "unsubmitted", "missing": True}},
            {"id": 3, "name": "Problem Set 1", "due_at": iso(n - timedelta(days=10)), "points_possible": 20,
             "submission_types": ["online_upload"], "published": True,
             "submission": {"workflow_state": "graded", "score": 18, "grade": "18", "submitted_at": iso(n - timedelta(days=11))}},
            {"id": 4, "name": "Midterm Exam", "due_at": iso(n + timedelta(days=5)), "points_possible": 100,
             "submission_types": ["on_paper"], "published": True, "submission": {"workflow_state": "unsubmitted"}},
            {"id": 6, "name": "Week 1 warm-up", "due_at": iso(n - timedelta(days=40)), "points_possible": 5,
             "submission_types": ["online_text_entry"], "published": True,
             "submission": {"workflow_state": "unsubmitted", "missing": True}},
            {"id": 5, "name": "Reflection (no date)", "due_at": None, "submission_types": ["online_text_entry"],
             "published": True, "submission": {"workflow_state": "unsubmitted"}},
        ]
        self.assignments[102] = [
            {"id": 20, "name": "Case Study Project", "due_at": iso(n + timedelta(hours=6)), "points_possible": 50,
             "submission_types": ["online_upload"], "published": True,
             "submission": {"workflow_state": "submitted", "submitted_at": iso(n - timedelta(hours=1))}},
            {"id": 21, "name": "Journal entries", "due_at": iso(n + timedelta(days=1)), "published": True,
             "submission_types": ["online_text_entry"], "submission": {"workflow_state": "unsubmitted"}},
        ]
        self.events = [
            {"id": 7001, "title": "Midterm review session", "context_code": "course_101",
             "start_at": iso(n + timedelta(days=4)), "end_at": iso(n + timedelta(days=4, hours=1)),
             "location_name": "Hall B"},
            {"id": 7002, "title": "Final Exam", "context_code": "course_102",
             "start_at": iso(n + timedelta(days=20)), "end_at": iso(n + timedelta(days=20, hours=2))},
            {"id": 7003, "title": "FIN 301 Lecture", "context_code": "course_101", "series_uuid": "abc",
             "start_at": iso(n + timedelta(days=1)), "end_at": iso(n + timedelta(days=1, minutes=75))},
        ]

    # ---------- transport ----------

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def paths(self) -> list[str]:
        return [p for _, p, _ in self.calls]

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = urlsplit(str(request.url))
        q = parse_qs(url.query)
        self.calls.append((request.method, url.path, q))
        assert request.method == "GET", f"proto_1 must never {request.method} to Canvas"
        if url.netloc != urlsplit(BASE).netloc:
            return httpx.Response(404)
        if request.headers.get("authorization") != f"Bearer {self.token}":
            return httpx.Response(401, json={"errors": [{"message": "Invalid access token."}]})
        if self.down:
            return httpx.Response(503, text="Service Unavailable")
        if self.rate_limit_next > 0:
            self.rate_limit_next -= 1
            return httpx.Response(403, text="403 Forbidden (Rate Limit Exceeded)")
        path = url.path.removeprefix("/api/v1/").lstrip("/")  # file downloads live outside /api/v1
        parts = path.split("/")
        if path == "users/self":
            return httpx.Response(200, json={"id": 77, "name": "Test Student"})
        if path == "users/self/profile":
            return httpx.Response(200, json={"id": 77, "name": "Test Student", "time_zone": "America/New_York"})
        if path == "courses":
            return self._page(request, q, self.courses)
        if parts[0] == "courses" and len(parts) == 2:
            c = next((c for c in self.courses if c["id"] == int(parts[1])), None)
            if c is None:
                return httpx.Response(404, json={"errors": [{"message": "The specified resource does not exist."}]})
            return httpx.Response(200, json={**c, "syllabus_body": self.syllabus.get(c["id"], "")})
        if parts[0] == "courses" and len(parts) == 3 and parts[2] == "assignments":
            cid = int(parts[1])
            if cid in self.fail_assignments_for:
                return httpx.Response(403, json={"status": "unauthorized",
                                                 "errors": [{"message": "user not authorized to perform that action"}]})
            return self._page(request, q, self.assignments.get(cid, []))
        if parts[0] == "courses" and len(parts) == 3 and parts[2] == "files":
            return httpx.Response(403, json={"status": "unauthorized"})
        if parts[0] == "files" and len(parts) == 3 and parts[2] == "download":
            fid = int(parts[1])
            if fid not in self.file_bytes:
                return httpx.Response(404)
            return httpx.Response(200, content=self.file_bytes[fid],
                                  headers={"content-type": self.files[fid]["content-type"]})
        if parts[0] == "files" and len(parts) == 2:
            f = self.files.get(int(parts[1]))
            return httpx.Response(200, json=f) if f else httpx.Response(404)
        if path == "calendar_events":
            ctx = set(q.get("context_codes[]", []))
            assert len(ctx) <= 10
            return self._page(request, q, [e for e in self.events if e["context_code"] in ctx])
        return httpx.Response(404, json={"errors": [{"message": "not found"}]})

    @staticmethod
    def _page(request: httpx.Request, q: dict, items: list) -> httpx.Response:
        per = int(q.get("per_page", ["10"])[0])
        page = int(q.get("page", ["1"])[0])
        chunk = items[(page - 1) * per: page * per]
        headers = {}
        if page * per < len(items):
            nxt = request.url.copy_set_param("page", str(page + 1))
            headers["Link"] = f'<{request.url}>; rel="current", <{nxt}>; rel="next"'
        return httpx.Response(200, headers={**headers, "content-type": "application/json"},
                              content=json.dumps(chunk).encode())
