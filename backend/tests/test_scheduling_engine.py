import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.db.session import SessionLocal
from app.services import scheduling_engine as engine
from tests.google_helpers import fake, gc  # noqa: F401

NY = ZoneInfo("America/New_York")
CAL = "me@example.com"
MON = date(2027, 3, 1)  # a Monday in the future
NOW = datetime(2027, 2, 28, 12, 0, tzinfo=NY)


def at(d, h, m=0):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=NY)


def slots(gc, **kw):
    with SessionLocal() as db:
        return asyncio.run(engine.find_slots(db, gc.app.state.gcal, now=kw.pop("now", NOW), **kw))


def hm(iso):
    return datetime.fromisoformat(iso).astimezone(NY).strftime("%a %H:%M")


def test_interval_helpers():
    a = lambda h1, h2: (at(MON, h1), at(MON, h2))
    assert engine.merge([a(9, 10), a(9, 11), a(12, 13), a(13, 14)]) == [a(9, 11), a(12, 14)]
    assert engine.subtract(a(8, 18), [a(9, 10), a(12, 13)]) == [a(8, 9), a(10, 12), a(13, 18)]


def test_two_hour_study_slots_avoid_busy_time_and_spread_over_days(gc, fake):
    gc.patch("/api/settings/scheduling", json={"study_hours": [{"start": "09:00", "end": "12:00"}], "buffer_min": 15})
    fake.add_event(CAL, "Lecture", at(MON, 9), at(MON, 10))  # Monday 9-10 busy (+15 min buffer)
    r = slots(gc, start_date=MON, end_date=MON + timedelta(days=2), duration_min=120, activity="study")
    assert r["source"] == "google"
    # Monday only has 10:15-12:00 left in study hours (1h45) -> too short for 2 hours
    assert [s["label"] for s in r["slots"]] == ["Tuesday 09:00–11:00", "Wednesday 09:00–11:00"]
    assert r["note"] == "Only 2 suitable window(s) found."
    assert all("within your study hours" in s["reasons"] for s in r["slots"])


def test_buffer_and_window_fit(gc, fake):
    gc.patch("/api/settings/scheduling", json={"study_hours": [{"start": "09:00", "end": "13:00"}], "buffer_min": 15})
    fake.add_event(CAL, "Lecture", at(MON, 9), at(MON, 10))
    r = slots(gc, start_date=MON, end_date=MON, duration_min=120, activity="study")
    assert [s["label"] for s in r["slots"]] == ["Monday 10:15–12:15"]  # after lecture + 15 min buffer, fits by 13:00


def test_days_available_blocked_time_and_local_events(gc, fake):
    gc.patch("/api/settings/scheduling", json={
        "working_hours": {"start": "08:00", "end": "12:00"}, "days_available": [0, 2],  # Mon & Wed only
        "blocked": [{"start": "08:00", "end": "10:00", "days": [0], "label": "Commute"}], "buffer_min": 0})
    gc.post("/api/events", json={"title": "Doctor", "start_at": at(MON, 10).isoformat(), "end_at": at(MON, 11).isoformat()})
    r = slots(gc, start_date=MON, end_date=MON + timedelta(days=2), duration_min=60, count=5)
    labels = [s["label"] for s in r["slots"]]
    assert "Monday 11:00–12:00" in labels  # 8-10 blocked, 10-11 doctor
    assert not any(l.startswith("Tuesday") for l in labels)  # not an available day
    assert any(l.startswith("Wednesday 08:00") for l in labels)


def test_gym_hours_used_for_gym(gc, fake):
    r = slots(gc, start_date=MON, end_date=MON, duration_min=60, activity="gym", count=2)
    for s in r["slots"]:
        h = datetime.fromisoformat(s["start"]).astimezone(NY).hour
        assert 6 <= h < 9 or 17 <= h < 21


def test_never_suggests_the_past(gc, fake):
    now = at(MON, 15, 7)
    r = slots(gc, start_date=MON, end_date=MON, duration_min=30, now=now, count=10)
    assert r["slots"] and all(datetime.fromisoformat(s["start"]) >= at(MON, 15, 15) for s in r["slots"])


def test_no_room_explains_why(gc, fake):
    gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "09:00", "end": "10:00"}})
    r = slots(gc, start_date=MON, end_date=MON, duration_min=120)
    assert r["slots"] == [] and "No free 120-minute window" in r["note"]


def test_free_periods_and_longest_block(gc, fake):
    gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "08:00", "end": "20:00"}, "min_free_min": 30})
    fake.add_event(CAL, "A", at(MON, 9), at(MON, 10))
    fake.add_event(CAL, "B", at(MON, 13), at(MON, 13, 50))
    with SessionLocal() as db:
        f = asyncio.run(engine.free_periods(db, gc.app.state.gcal, MON, now=NOW))
        after4 = asyncio.run(engine.free_periods(db, gc.app.state.gcal, MON, after="16:00", now=NOW))
    assert [x["start"] for x in f["free"]] == ["08:00", "10:00", "13:50"]
    assert f["longest"] == {"start": "13:50", "end": "20:00", "minutes": 370}
    assert after4["free"] == [{"start": "16:00", "end": "20:00", "minutes": 240}]


def test_dst_spring_forward_day(gc, fake):
    # Sunday March 14, 2027: clocks jump 02:00 -> 03:00 in New York (23-hour day)
    dst = date(2027, 3, 14)
    gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "00:00", "end": "24:00"}, "min_free_min": 30})
    with SessionLocal() as db:
        f = asyncio.run(engine.free_periods(db, gc.app.state.gcal, dst, now=NOW))
    assert f["total_free_minutes"] == 23 * 60


def test_offline_falls_back_to_cached_events(gc, fake):
    fake.add_event(CAL, "Lecture", at(MON, 9), at(MON, 12))
    gc.post("/api/calendar/sync")
    gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "09:00", "end": "13:00"}, "buffer_min": 0})
    fake.fail_next = [503] * 10
    r = slots(gc, start_date=MON, end_date=MON, duration_min=60)
    assert r["source"] == "cached" and [s["label"] for s in r["slots"]] == ["Monday 12:00–13:00"]


def test_analysis_and_api(gc, fake):
    gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "08:00", "end": "18:00"}})
    fake.add_event(CAL, "Meeting", at(MON, 10), at(MON, 12))
    fake.add_event(CAL, "Call", at(MON, 11), at(MON, 11, 30))  # overlaps Meeting
    gc.post("/api/calendar/sync")
    a = gc.get("/api/calendar/analysis", params={"start_date": str(MON), "days": 3}).json()
    mon = a["days"][0]
    assert mon["events"] == 2 and mon["busy_minutes"] == 120 and mon["conflicts"] == ["Call ↔ Meeting"]
    assert a["busiest_day"].startswith("Monday") and a["conflict_count"] == 1
    assert mon["longest_free"]["minutes"] == 360  # 12:00-18:00
    fb = gc.get("/api/calendar/free-busy", params={"start": at(MON, 0).isoformat(), "end": at(MON, 23).isoformat()}).json()
    assert len(fb["busy"]) == 1 and fb["source"] == "google"  # overlapping events merged
    r = gc.get("/api/calendar/availability", params={"start_date": str(MON), "end_date": str(MON), "duration": 60}).json()
    assert r["slots"]


def test_preferences_validation(gc):
    assert gc.patch("/api/settings/scheduling", json={"buffer_min": 500}).status_code == 422
    assert gc.patch("/api/settings/scheduling", json={"working_hours": {"start": "18:00", "end": "08:00"}}).status_code == 422
    assert gc.patch("/api/settings/scheduling", json={"days_available": [9]}).status_code == 422
    p = gc.patch("/api/settings/scheduling", json={"default_duration_min": 45, "confirm_before_creating": False}).json()
    assert p["default_duration_min"] == 45 and p["confirm_before_creating"] is False
    assert gc.get("/api/settings/scheduling").json()["default_duration_min"] == 45
