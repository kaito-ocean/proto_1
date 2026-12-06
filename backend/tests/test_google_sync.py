from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from tests.google_helpers import fake, gc  # noqa: F401  (fixtures)

NY = ZoneInfo("America/New_York")
UTC = timezone.utc


def day_at(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=NY)


def today():
    return datetime.now(NY).date()


def sched(gc, start, end=None):
    return gc.get("/api/schedule", params={"start": str(start), **({"end": str(end)} if end else {})}).json()


def test_full_then_incremental_sync(gc, fake):
    d = today()
    a = fake.add_event("me@example.com", "Dentist", day_at(d, 10), day_at(d, 11), location="Main St")
    fake.add_event("me@example.com", "Gym", day_at(d, 18), day_at(d, 19))
    gc.post("/api/calendar/sync")
    items = {i["title"]: i for i in sched(gc, d) if i["kind"] == "google"}
    assert set(items) == {"Dentist", "Gym"} and items["Dentist"]["location"] == "Main St"
    assert items["Dentist"]["calendar_name"] == "Personal" and items["Dentist"]["writable"]

    # changes made outside proto_1: one edited, one deleted, one added -> only changes are fetched
    fake.events["me@example.com"][a["id"]].update(summary="Dentist (moved)", _v=fake.version + 1)
    fake.version += 1
    gym_id = next(e for e in fake.events["me@example.com"].values() if e["summary"] == "Gym")["id"]
    fake._delete("me@example.com", gym_id)
    fake.add_event("me@example.com", "Lunch", day_at(d, 12), day_at(d, 13))
    before = len(fake.calls)
    r = gc.post("/api/calendar/sync").json()
    assert r["changes"] == 3 and r["error"] is None
    list_calls = [c for c in fake.calls[before:] if c[1].endswith("/events")]
    assert len(list_calls) == 1  # one incremental request, not a full download
    assert {i["title"] for i in sched(gc, d) if i["kind"] == "google"} == {"Dentist (moved)", "Lunch"}


def test_expired_sync_token_triggers_full_resync(gc, fake):
    d = today()
    fake.add_event("me@example.com", "A", day_at(d, 9), day_at(d, 10))
    gc.post("/api/calendar/sync")
    fake.invalid_sync_tokens = {f"sync-me@example.com-{fake.version}"}
    fake.add_event("me@example.com", "B", day_at(d, 11), day_at(d, 12))
    assert gc.post("/api/calendar/sync").json()["error"] is None
    assert {i["title"] for i in sched(gc, d) if i["kind"] == "google"} == {"A", "B"}


def test_pagination_and_rate_limit_retries(gc, fake):
    d = today()
    for i in range(260):  # more than one page (250)
        start = day_at(d, 0) + timedelta(minutes=5 * i)
        fake.add_event("me@example.com", f"E{i}", start, start + timedelta(minutes=5))
    fake.fail_next = [429, 403, 500]  # rate limited twice, then a server error: all retried
    r = gc.post("/api/calendar/sync").json()
    assert r["error"] is None and r["changes"] == 260
    assert len([i for i in sched(gc, d) if i["kind"] == "google"]) == 260


def test_expired_access_token_is_refreshed_transparently(gc, fake):
    gc.post("/api/calendar/sync")
    fake.expire_access_tokens()
    gc.app.state.google.access_expires = 10**12  # app still thinks its token is valid -> gets 401 -> refreshes
    fake.add_event("me@example.com", "X", day_at(today(), 9), day_at(today(), 10))
    assert gc.post("/api/calendar/sync").json()["error"] is None
    assert fake.refresh_count >= 1


def test_offline_keeps_last_copy_and_reports(gc, fake):
    d = today()
    fake.add_event("me@example.com", "Cached", day_at(d, 9), day_at(d, 10))
    gc.post("/api/calendar/sync")
    fake.fail_next = [503] * 10
    r = gc.post("/api/calendar/sync").json()
    assert "error (503)" in r["error"]
    assert [i["title"] for i in sched(gc, d) if i["kind"] == "google"] == ["Cached"]  # app still works
    assert "503" in gc.get("/api/calendar/status").json()["error"]


def test_revoked_access_is_reported_not_crashing(gc, fake):
    gc.post("/api/calendar/sync")
    fake.revoke_all()
    gc.app.state.google.access_expires = 0
    r = gc.post("/api/calendar/sync").json()
    assert "Reconnect" in r["error"]
    st = gc.get("/api/calendar/status").json()
    assert st["needs_reauth"] and not st["connected"]
    assert gc.get("/api/schedule").status_code == 200  # the rest of the app keeps working


def test_multiple_calendars_and_selection(gc, fake):
    d = today()
    fake.add_calendar("team#group@group.calendar.google.com", "Team", role="reader", color="#0b8043")
    fake.add_calendar("hidden@group.calendar.google.com", "Holidays", selected=False)
    fake.add_event("team#group@group.calendar.google.com", "Standup", day_at(d, 9), day_at(d, 9, 15))
    fake.add_event("hidden@group.calendar.google.com", "Holiday", day_at(d, 0), day_at(d, 23))
    cals = {c["summary"]: c for c in gc.get("/api/calendar/calendars").json()}
    assert cals["Personal"]["primary"] and cals["Team"]["selected"] and not cals["Holidays"]["selected"]
    assert not cals["Team"]["writable"] and cals["Team"]["color"] == "#0b8043"
    assert {i["title"] for i in sched(gc, d) if i["kind"] == "google"} == {"Standup"}
    gc.patch("/api/calendar/calendars", json={"id": "hidden@group.calendar.google.com", "selected": True})
    assert {i["title"] for i in sched(gc, d) if i["kind"] == "google"} == {"Standup", "Holiday"}
    gc.patch("/api/calendar/calendars", json={"id": "team#group@group.calendar.google.com", "selected": False})
    assert {i["title"] for i in sched(gc, d) if i["kind"] == "google"} == {"Holiday"}


def test_all_day_events_dont_block_time_and_dst(gc, fake):
    # Sunday Nov 7, 2027: US clocks fall back (25-hour day in New York). A future date, so the test
    # stays inside the sync window whenever it runs.
    from datetime import date
    dst = date(2027, 11, 7)
    fake.add_all_day("me@example.com", "Birthday", "2027-11-07")
    fake.add_event("me@example.com", "Brunch", day_at(dst, 11), day_at(dst, 12))
    fake.add_event("me@example.com", "Free time block", day_at(dst, 11), day_at(dst, 12), transparency="transparent")
    gc.post("/api/calendar/sync")
    items = {i["title"]: i for i in sched(gc, dst) if i["kind"] == "google"}
    assert items["Birthday"]["all_day"]
    bday_start = datetime.fromisoformat(items["Birthday"]["start_at"]).astimezone(NY)
    bday_end = datetime.fromisoformat(items["Birthday"]["end_at"]).astimezone(NY)
    assert (bday_start.hour, bday_end.date()) == (0, date(2027, 11, 8))
    # real elapsed time (compare in UTC; same-zone subtraction in Python compares wall clocks)
    assert bday_end.astimezone(UTC) - bday_start.astimezone(UTC) == timedelta(hours=25)
    assert datetime.fromisoformat(items["Brunch"]["start_at"]).astimezone(NY).hour == 11  # EST, after the change
    # neither the all-day event nor the 'free' event conflicts with brunch
    assert items["Brunch"]["conflicts_with"] == []


def test_google_and_local_events_conflict(gc, fake):
    d = today()
    fake.add_event("me@example.com", "Meeting", day_at(d, 14), day_at(d, 15))
    gc.post("/api/calendar/sync")
    gc.post("/api/events", json={"title": "Study", "start_at": day_at(d, 14, 30).isoformat(),
                                 "end_at": day_at(d, 16).isoformat()})
    items = {i["title"]: i for i in sched(gc, d)}
    assert items["Meeting"]["conflicts_with"] and items["Study"]["conflicts_with"]


def test_recurring_event_details(gc, fake):
    d = today()
    fake.add_event("me@example.com", "Spanish class", day_at(d, 17), day_at(d, 18),
                   recurrence=["RRULE:FREQ=WEEKLY;COUNT=4"])
    gc.post("/api/calendar/sync")
    week = [i for i in sched(gc, d, d + timedelta(days=21)) if i["kind"] == "google"]
    assert len(week) == 4 and all(i["recurring"] for i in week)
    detail = gc.get(f"/api/calendar/events/{week[1]['google_ref']}").json()
    assert detail["recurrence_text"] == "Weekly, 4 times" and detail["recurring_event_id"]


def test_disconnect_forgets_the_local_copy(gc, fake):
    fake.add_event("me@example.com", "Private", day_at(today(), 9), day_at(today(), 10))
    gc.post("/api/calendar/sync")
    gc.post("/api/google/disconnect")
    assert gc.get("/api/calendar/calendars").json() == []
    assert not [i for i in sched(gc, today()) if i["kind"] == "google"]
