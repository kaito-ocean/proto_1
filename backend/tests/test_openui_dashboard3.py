"""Dashboard 3: page-only reads and actions for the personal command center (real data only, nothing academic)."""


def read(c, name, **args):
    return c.post(f"/api/openui-web/page-reads/{name}", json=args)


def act(c, name, **args):
    return c.post(f"/api/openui-web/page-actions/{name}", json=args)


def test_overview_tasks_habits_and_timers(client):
    h = client.post("/api/habits", json={"name": "Read", "frequency": "daily"}).json()
    t = client.post("/api/tasks", json={"title": "Call Sam", "priority": "urgent", "estimated_minutes": 30}).json()
    r = read(client, "d3_overview")
    assert r.status_code == 200, r.text
    o = r.json()
    assert [x["title"] for x in o["tasks"]] == ["Call Sam"]
    assert o["tasks"][0]["estimate"] == "~30m" and o["tasks"][0]["state"] == "open"
    assert o["habits"][0]["name"] == "Read" and len(o["habits"][0]["marks"]) == 7 and len(o["habit_days"]) == 7
    assert o["stats"]["habits"] == "0/1"
    assert {"from", "to", "now", "blocks", "free"} <= set(o["timeline"])
    assert set(o["agent"]) >= {"working", "results", "history"}

    assert act(client, "d3_task", id=t["id"], action="start").json()["ok"]
    assert read(client, "d3_overview").json()["tasks"][0]["state"] == "running"
    act(client, "d3_task", id=t["id"], action="pause")
    assert read(client, "d3_overview").json()["tasks"][0]["state"] == "paused"
    act(client, "d3_task", id=t["id"], action="complete")
    o = read(client, "d3_overview").json()
    assert o["tasks"] == [] and o["stats"]["done"] == 1
    assert act(client, "d3_task", id=t["id"], action="delete").status_code == 422  # only start/pause/complete

    client.post("/api/openui-web/data/toggle_habit", json={"id": h["id"]})
    assert read(client, "d3_overview").json()["habits"][0]["done"] is True


def test_notifications_leave_out_school_and_can_be_dismissed(client):
    from app.db.models import Notification
    from app.db.session import SessionLocal
    db = SessionLocal()
    db.add_all([Notification(kind="task_overdue", title="“Call Sam” is overdue", dedupe_key="a"),
                Notification(kind="assignment_due", title="Essay due tomorrow", dedupe_key="b")])
    db.commit()
    db.close()
    notes = read(client, "d3_overview").json()["notifications"]
    assert [n["title"] for n in notes] == ["“Call Sam” is overdue"]
    assert act(client, "d3_notification_read", id=notes[0]["id"]).json()["ok"]
    assert read(client, "d3_overview").json()["notification_count"] == 0


def test_weather_without_a_location_is_a_note_not_numbers(client):
    w = read(client, "d3_weather").json()
    assert w["ok"] is False and w["message"] and w["hours"] == [] and w["temp"] == ""


def test_analytics_ranges(client):
    client.post("/api/tasks", json={"title": "Essay"})
    for days in (7, 30, 90):
        a = read(client, "d3_analytics", days=days).json()
        assert a["days"] == days and len(a["tasks"]["labels"]) == days and len(a["habits"]["labels"]) == days
    assert read(client, "d3_analytics", days="x").json()["days"] == 7
    assert read(client, "d3_analytics").json()["tasks"]["open"] == 1
