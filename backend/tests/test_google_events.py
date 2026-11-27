from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from tests.google_helpers import fake, gc  # noqa: F401

NY = ZoneInfo("America/New_York")
CAL = "me@example.com"


def tomorrow():
    return datetime.now(NY).date() + timedelta(days=1)


def at(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=NY).isoformat()


def gitems(gc, d, end=None):
    r = gc.get("/api/schedule", params={"start": str(d), **({"end": str(end)} if end else {})}).json()
    return [i for i in r if i["kind"] == "google"]


def test_create_timed_event_with_reminder(gc, fake):
    d = tomorrow()
    r = gc.post("/api/calendar/events", json={"title": "Gym", "start": at(d, 18), "end": at(d, 19),
                                              "location": "Campus gym", "reminder_minutes": [30]})
    assert r.status_code == 201
    sent = fake.inserts[-1]
    body = sent["body"]
    assert sent["sendUpdates"] == "none"  # no guests -> nobody emailed
    assert body["start"]["timeZone"] == "America/New_York" and body["start"]["dateTime"].endswith("-05:00")
    assert body["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]}
    assert len(body["id"]) == 32 and set(body["id"]) <= set("0123456789abcdef")  # client-made id (base32hex-safe)
    assert [i["title"] for i in gitems(gc, d)] == ["Gym"]


def test_guests_are_invited_only_when_present(gc, fake):
    d = tomorrow()
    gc.post("/api/calendar/events", json={"title": "Meeting with John", "start": at(d, 14), "end": at(d, 15),
                                          "attendees": ["john@example.com"]})
    assert fake.inserts[-1]["sendUpdates"] == "all"
    assert gc.post("/api/calendar/events", json={"title": "x", "start": at(d, 9), "end": at(d, 10),
                                                 "attendees": ["not-an-email"]}).status_code == 422


def test_retry_after_network_glitch_doesnt_duplicate(gc, fake):
    import asyncio
    from app.db.session import SessionLocal
    from app.integrations.google_calendar import event_service as ev
    d = tomorrow()
    gc.post("/api/calendar/sync")
    data = ev.EventCreateIn(title="Study", start=datetime.fromisoformat(at(d, 10)), end=datetime.fromisoformat(at(d, 12)))
    with SessionLocal() as db:
        asyncio.run(ev.create_event(db, gc.app.state.gcal, data, event_id="abc123def456"))
        # second attempt with the same id (e.g. the first response was lost): 409 -> reuse, no duplicate
        item = asyncio.run(ev.create_event(db, gc.app.state.gcal, data, event_id="abc123def456"))
    assert item["id"] == "abc123def456"
    assert sum(1 for e in fake.events[CAL].values() if e["summary"] == "Study") == 1


def test_validation_and_read_only_calendars(gc, fake):
    d = tomorrow()
    assert gc.post("/api/calendar/events", json={"title": "x", "start": at(d, 10), "end": at(d, 9)}).status_code == 422
    assert gc.post("/api/calendar/events", json={"title": "x", "start": at(d, 10)}).status_code == 422
    fake.add_calendar("team@group.calendar.google.com", "Team", role="reader")
    gc.post("/api/calendar/sync")
    r = gc.post("/api/calendar/events", json={"title": "x", "start": at(d, 9), "end": at(d, 10),
                                              "calendar_id": "team@group.calendar.google.com"})
    assert r.status_code == 422 and "only view" in r.json()["detail"]


def test_all_day_and_multi_day_events(gc, fake):
    d = tomorrow()
    gc.post("/api/calendar/events", json={"title": "Conference", "all_day": True, "start_date": str(d),
                                          "end_date": str(d + timedelta(days=2))})
    body = fake.inserts[-1]["body"]
    assert body["start"] == {"date": str(d)} and body["end"] == {"date": str(d + timedelta(days=3))}  # exclusive end
    assert all(i["all_day"] for i in gitems(gc, d))


def test_move_event_keeps_duration_and_detects_conflicts(gc, fake):
    d = tomorrow()
    gc.post("/api/calendar/events", json={"title": "Gym", "start": at(d, 18), "end": at(d, 19, 30)})
    gc.post("/api/events", json={"title": "Dinner", "start_at": at(d, 19), "end_at": at(d, 20)})
    gym = gitems(gc, d)[0]
    c = gc.get("/api/calendar/conflicts", params={"start": at(d, 19), "end": at(d, 20, 30), "exclude_ref": gym["google_ref"]}).json()
    assert [x["title"] for x in c] == ["Dinner"]
    gc.patch(f"/api/calendar/events/{gym['google_ref']}", json={"start": at(d, 19)})  # "move from 6 to 7"
    moved = gitems(gc, d)[0]
    s, e = datetime.fromisoformat(moved["start_at"]).astimezone(NY), datetime.fromisoformat(moved["end_at"]).astimezone(NY)
    assert (s.hour, e.hour, e.minute) == (19, 20, 30)


def test_recurring_changes_need_a_scope(gc, fake):
    d = tomorrow()
    gc.post("/api/calendar/events", json={"title": "Study group", "start": at(d, 16), "end": at(d, 17),
                                          "recurrence": ["RRULE:FREQ=WEEKLY;COUNT=3"]})
    occ = gitems(gc, d, d + timedelta(days=15))
    assert len(occ) == 3 and all(o["recurring"] for o in occ)
    second = occ[1]["google_ref"]
    r = gc.patch(f"/api/calendar/events/{second}", json={"title": "x"})
    assert r.status_code == 409 and r.json()["needs_scope"]
    # just this occurrence
    gc.patch(f"/api/calendar/events/{second}", params={"scope": "this"}, json={"start": at(d + timedelta(days=7), 18)})
    hours = sorted(datetime.fromisoformat(o["start_at"]).astimezone(NY).hour for o in gitems(gc, d, d + timedelta(days=15)))
    assert hours == [16, 16, 18]
    # whole series: new time of day. Exactly 3 occurrences remain (no stale copies of the old times).
    # (Whether Google keeps a separately-moved occurrence's own time is Google's call; not asserted.)
    first = gitems(gc, d)[0]["google_ref"]
    gc.patch(f"/api/calendar/events/{first}", params={"scope": "series"}, json={"start": at(d, 15)})
    starts = [datetime.fromisoformat(o["start_at"]).astimezone(NY).hour for o in gitems(gc, d, d + timedelta(days=15))]
    assert len(starts) == 3 and starts.count(15) >= 2


def test_make_event_recurring(gc, fake):
    d = tomorrow()
    gc.post("/api/calendar/events", json={"title": "Study", "start": at(d, 10), "end": at(d, 11)})
    ref = gitems(gc, d)[0]["google_ref"]
    gc.patch(f"/api/calendar/events/{ref}", json={"recurrence": ["RRULE:FREQ=WEEKLY;COUNT=4"]})
    assert len(gitems(gc, d, d + timedelta(days=30))) == 4


def test_delete_single_series_and_already_deleted(gc, fake):
    d = tomorrow()
    gc.post("/api/calendar/events", json={"title": "Dentist", "start": at(d, 9), "end": at(d, 10)})
    gc.post("/api/calendar/events", json={"title": "Class", "start": at(d, 11), "end": at(d, 12),
                                          "recurrence": ["RRULE:FREQ=DAILY;COUNT=3"]})
    items = {i["title"]: i for i in gitems(gc, d)}
    dentist = items["Dentist"]["google_ref"]
    assert gc.delete(f"/api/calendar/events/{dentist}").json()["deleted"] == "Dentist"
    assert gc.delete(f"/api/calendar/events/{items['Class']['google_ref']}").status_code == 409  # which one?
    r = gc.delete(f"/api/calendar/events/{items['Class']['google_ref']}", params={"scope": "series"}).json()
    assert r["scope"] == "series"
    assert gitems(gc, d, d + timedelta(days=5)) == []
    # deleted in Google meanwhile -> handled gracefully
    gc.post("/api/calendar/events", json={"title": "Temp", "start": at(d, 13), "end": at(d, 14)})
    temp = gitems(gc, d)[0]
    eid = next(e["id"] for e in fake.events[CAL].values() if e["summary"] == "Temp")
    fake._delete(CAL, eid)
    assert gc.delete(f"/api/calendar/events/{temp['google_ref']}").json()["already_deleted"] is True


def test_google_errors_are_readable(gc, fake):
    d = tomorrow()
    gc.post("/api/calendar/sync")
    gc.app.state.gsync.state.synced_at = __import__("app.db.models", fromlist=["utcnow"]).utcnow()  # fresh
    fake.fail_next = [500] * 10
    r = gc.post("/api/calendar/events", json={"title": "x", "start": at(d, 9), "end": at(d, 10)})
    assert r.status_code == 502 and "Google Calendar error (500)" in r.json()["detail"]
