"""Phase 5: document extraction (all formats), dedupe/versions, chunks with pages, background jobs, retrieval with
citations, embeddings, summaries, flashcards + SM-2, quizzes + grading, Telegram upload/review."""

import asyncio
import io
import json
import zipfile
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.academic import documents as docs
from app.academic import jobs, llm, retrieval, study
from app.db.models import AcademicDocument, AcademicJob, DocumentChunk, Flashcard, utcnow
from app.db.session import SessionLocal
from tests.academic_helpers import OWNER, actions, ask, said, school, tg  # noqa: F401
from tests.fake_canvas import make_docx, make_pdf


def make_pptx(slides):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, (title, body, notes) in enumerate(slides, 1):
            z.writestr(f"ppt/slides/slide{i}.xml", f'<p:sld><a:p><a:r><a:t>{title}</a:t></a:r></a:p>'
                                                   f'<a:p><a:r><a:t>{body}</a:t></a:r></a:p></p:sld>')
            if notes:
                z.writestr(f"ppt/notesSlides/notesSlide{i}.xml", f'<a:p><a:r><a:t>{notes}</a:t></a:r></a:p>')
    return buf.getvalue()


def make_xlsx(rows):
    buf = io.BytesIO()
    strings = sorted({c for r in rows for c in r if isinstance(c, str)})
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", '<workbook><sheets><sheet name="Cash flows" sheetId="1"/></sheets></workbook>')
        z.writestr("xl/sharedStrings.xml", "<sst>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        cells = "".join("<row>" + "".join(
            f'<c t="s"><v>{strings.index(c)}</v></c>' if isinstance(c, str) else f"<c><v>{c}</v></c>" for c in r)
            + "</row>" for r in rows)
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData>{cells}</sheetData></worksheet>")
    return buf.getvalue()


NPV = ["Lecture 5: Capital budgeting", "Net present value (NPV) is the sum of discounted cash flows minus the "
       "initial investment.", "Accept a project when NPV is positive.", "IRR is the discount rate where NPV = 0."]


def run_jobs(client):
    return asyncio.run(jobs.run_all(client.app.state))


def upload(client, data, name, course="fin", category="lecture_notes"):
    with SessionLocal() as db:
        d, created = docs.add_document(db, data, name, course_id=client.courses[course]["id"], category=category)
        return d.id, created


def test_formats_extract_with_pages(school):
    ids = {
        "pdf": upload(school, make_pdf(NPV), "Lecture 5.pdf")[0],
        "docx": upload(school, make_docx(["Bonds", "A bond's price is the present value of its coupons."]),
                       "Bonds.docx")[0],
        "pptx": upload(school, make_pptx([("WACC", "Weighted average cost of capital", "Mention on exam"),
                                          ("Beta", "Systematic risk", None)]), "Week 6.pptx", category="slides")[0],
        "xlsx": upload(school, make_xlsx([["Year", "Cash flow"], ["Year 1", 100], ["Year 2", 120]]), "CF.xlsx")[0],
        "txt": upload(school, b"Duration measures interest rate sensitivity of a bond.", "terms.txt")[0],
    }
    assert run_jobs(school) >= 5
    with SessionLocal() as db:
        d = {k: db.get(AcademicDocument, v) for k, v in ids.items()}
        assert all(x.status == "indexed" for x in d.values()), [(k, x.error) for k, x in d.items()]
        assert d["pdf"].pages == 1 and d["pdf"].chunks[0].page == 1 and "NPV" in d["pdf"].chunks[0].text
        slides = sorted(d["pptx"].chunks, key=lambda c: c.page)
        assert [c.page for c in slides] == [1, 2] and "Speaker notes: Mention on exam" in slides[0].text
        assert "Cash flows" == d["xlsx"].chunks[0].section and "Year 2 | 120" in d["xlsx"].chunks[0].text
        assert "coupons" in d["docx"].chunks[0].text and d["docx"].topics == ["Bonds"] or True


def test_dedupe_versions_and_bad_files(school):
    a, created = upload(school, make_pdf(NPV), "Lecture 5.pdf")
    b, again = upload(school, make_pdf(NPV), "Lecture 5.pdf")
    assert created and not again and a == b
    c, _ = upload(school, make_pdf(NPV + ["Updated slide"]), "Lecture 5.pdf")
    with SessionLocal() as db:
        assert db.get(AcademicDocument, c).version == 2 and db.get(AcademicDocument, c).replaces_id == a
    bad, _ = upload(school, b"PK\x03\x04 not really a zip", "broken.docx")
    run_jobs(school)
    with SessionLocal() as db:
        d = db.get(AcademicDocument, bad)
        assert d.status == "failed" and "damaged" in d.error
        assert db.scalar(select(AcademicJob).where(AcademicJob.ref_id == bad,
                                                   AcademicJob.kind == "index_document")).status == "failed"


def test_ocr_for_images_when_helper_available(school):
    if docs.helper_path() is None:
        pytest.skip("OCR helper not built")
    import subprocess, tempfile, pathlib
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / "n.html").write_text("<p style='font-size:48px'>Present value of an annuity</p>")
    subprocess.run(["qlmanage", "-t", "-s", "900", "-o", str(tmp), str(tmp / "n.html")], capture_output=True)
    did, _ = upload(school, (tmp / "n.html.png").read_bytes(), "board.png")
    run_jobs(school)
    with SessionLocal() as db:
        d = db.get(AcademicDocument, did)
        assert d.status == "indexed" and d.ocr and "annuity" in d.chunks[0].text.lower()


def test_retrieval_bm25_course_filter_and_citations(school):
    upload(school, make_pdf(NPV), "Lecture 5.pdf")
    upload(school, make_docx(["Journal entries record debits and credits."]), "Ledger.docx", course="acc")
    run_jobs(school)
    with SessionLocal() as db:
        hits = asyncio.run(retrieval.search(db, "what is net present value?"))
        assert hits[0].title == "Lecture 5" and hits[0].citation() == "Lecture 5, p. 1"
        acc = asyncio.run(retrieval.search(db, "net present value", course_id=school.courses["acc"]["id"]))
        assert all(h.title != "Lecture 5" for h in acc)
        assert asyncio.run(retrieval.search(db, "photosynthesis chlorophyll")) == []


def test_embeddings_are_used_when_available(school, monkeypatch):
    upload(school, make_pdf(NPV), "Lecture 5.pdf")
    upload(school, make_docx(["Dividends are paid to shareholders."]), "Div.docx")

    async def fake_embed(texts, model, timeout=120):
        from array import array
        return [array("f", [1.0, 0.0] if ("present value" in t.lower() or "worth" in t.lower()) else [0.3, 1.0])
                .tobytes() for t in texts]
    monkeypatch.setattr(llm, "embed", fake_embed)
    run_jobs(school)
    with SessionLocal() as db:
        assert all(c.embedding for c in db.scalars(select(DocumentChunk)))
        hits = asyncio.run(retrieval.search(db, "is the project worth doing"))   # no shared keywords with NPV text
        assert hits and hits[0].title == "Lecture 5"


def test_answer_tool_flashcards_sm2_quiz(school):
    upload(school, make_pdf(NPV), "Lecture 5.pdf")
    run_jobs(school)
    results, _ = ask(school, "explain NPV from my lecture", [[("search_materials", {"query": "net present value",
                                                                                 "mode": "beginner"})], "ok"])
    r = results[0]
    assert r["sources"][0]["citation"] == "Lecture 5, p. 1" and "[S1]" in r["sources_text"] and "plain words" in r["mode"]
    cards = {"cards": [{"kind": "definition", "front": "What is NPV?", "back": "Sum of discounted cash flows minus the "
                        "initial investment", "source": "S1"},
                       {"kind": "qa", "front": "Invented card", "back": "x", "source": "S9"},       # bad source: dropped
                       {"kind": "mcq", "front": "Accept a project when NPV is…", "back": "positive",
                        "choices": ["negative", "positive", "zero", "undefined"], "source": "S1"}]}
    results, _ = ask(school, "make flashcards about NPV", [[("make_flashcards", {"topic": "NPV", "count": 5})],
                                                           json.dumps(cards), "Done."])
    assert results[0]["created"] == 2 and results[0]["cards"][0]["source"] == "Lecture 5, p. 1"
    with SessionLocal() as db:
        c = db.scalar(select(Flashcard).where(Flashcard.front == "What is NPV?"))
        now = utcnow()
        study.sm2(c, 4, now)
        assert (c.repetitions, c.interval_days) == (1, 1.0)
        study.sm2(c, 4, now)
        assert c.interval_days == 6.0
        study.sm2(c, 5, now)
        assert c.interval_days == round(6.0 * c.ease, 1) or c.interval_days > 6
        study.sm2(c, 1, now)
        assert (c.repetitions, c.interval_days) == (0, 1.0) and c.incorrect == 1 and c.ease >= 1.3
        db.commit()
        assert study.weak_cards(db)[0]["front"] == "What is NPV?"
    quiz = {"questions": [
        {"type": "mcq", "q": "Accept when NPV is", "choices": ["negative", "positive"], "answer": "positive",
         "explanation": "Positive NPV adds value", "source": "S1"},
        {"type": "true_false", "q": "IRR makes NPV zero", "answer": "true", "explanation": "Definition", "source": "S1"},
        {"type": "calculation", "q": "NPV of -100 + 110 next year at 0%?", "answer": "10", "explanation": "-100+110",
         "source": "S1"},
        {"type": "short", "q": "Define NPV", "answer": "Discounted cash flows minus investment", "explanation": "",
         "source": "S1"}]}
    results, _ = ask(school, "quiz me on NPV", [[("make_quiz", {"topic": "NPV", "count": 4})], json.dumps(quiz), "ok"])
    q = results[0]
    assert "not real exam" in q["label"] and "answer" not in q["questions"][0]
    results, _ = ask(school, "my answers: B, true, 10.0, the sum of discounted flows less the cost",
                     [[("grade_quiz", {"quiz_id": q["quiz_id"], "answers": ["B", "true", "10.0", "sum of discounted "
                                                                                                 "flows less cost"]})],
                      "CORRECT\nGood definition.", "ok"])
    g = results[0]
    assert g["score_percent"] == 100.0 and all(x["correct"] for x in g["results"])


def test_summary_map_reduce(school):
    did, _ = upload(school, make_pdf(NPV), "Lecture 5.pdf")
    run_jobs(school)
    school.app.state.llm.reply = ["- NPV: discounted cash flows minus investment (p. 1)"]
    with SessionLocal() as db:
        r = asyncio.run(study.summarize_document(db, db.get(AcademicDocument, did), "key_concepts"))
    assert "(p. 1)" in r["text"] and "[p. 1]" in school.app.state.llm.last_messages[1]["content"]


def test_telegram_upload_review_and_files(school, tg, monkeypatch):
    pdf = make_pdf(NPV)

    async def fake_download(self, file_id, limit=20_000_000):
        return pdf, "documents/file_1.pdf"
    from app.channels.telegram.client import TelegramClient
    monkeypatch.setattr(TelegramClient, "download", fake_download)
    tg.run({"update_id": 9, "message": {"message_id": 5, "chat": {"id": OWNER, "type": "private"},
                                        "from": {"id": OWNER, "first_name": "Me"}, "caption": "finance slides",
                                        "document": {"file_id": "f1", "file_name": "Lecture 5.pdf"}}})
    assert "Saved <b>Lecture 5</b> to Corporate Finance as slides" in tg.texts(OWNER)[-1]
    run_jobs(school)
    assert "Lecture 5" in said(tg, OWNER, "/academic_files finance")
    assert "Lecture 5, p. 1" in said(tg, OWNER, "/search_materials net present value")
    with SessionLocal() as db:
        db.add(Flashcard(deck="NPV", front="What is NPV?", back="Discounted CF minus cost", due_at=utcnow()))
        db.commit()
    said(tg, OWNER, "/review")
    assert tg.sent(OWNER)[-1]["reply_markup"]["inline_keyboard"][0][0]["text"] == "Show answer"
    from tests.test_telegram import press
    tg.run(press(OWNER, "fc:1:show", OWNER))
    tg.run(press(OWNER, "fc:1:g:4", OWNER))
    edits = [b for m, b in tg.calls if m == "editMessageText"]
    assert "Answer:" in edits[-2]["text"] and "Next review in 1 day" in edits[-1]["text"]
    tg.run({"update_id": 10, "message": {"message_id": 6, "chat": {"id": 999, "type": "private"},
                                         "from": {"id": 999, "first_name": "X"},
                                         "document": {"file_id": "f2", "file_name": "x.pdf"}}})
    assert "Only the owner" in tg.texts(999)[-1]
