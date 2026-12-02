"""To-Do List: views, projects, subtasks (auto-complete parent), repeats, undo, quick add, reminders, AI helpers, chat."""

from datetime import datetime, timedelta, timezone

from tests.test_crud_tools import confirm, propose

UTC = timezone.utc


def _now():
    return datetime.now(UTC)


def _iso(dt):
    return dt.isoformat()


def test_views_projects_search_and_counts(client):
    uni = client.post("/api/tasks/projects", json={"name": "University", "color": "purple"}).json()
    assert uni["color"] == "purple" and uni["open_count"] == 0
    assert client.post("/api/tasks/projects", json={"name": "university"}).status_code == 422  # no duplicates
    t1 = client.post("/api/tasks", json={"title": "Overdue essay", "due_at": _iso(_now() - timedelta(hours=3)),
                                         "priority": "high", "project_id": uni["id"], "tags": ["writing"]}).json()
    t2 = client.post("/api/tasks", json={"title": "Buy milk"}).json()
    t3 = client.post("/api/tasks", json={"title": "Trip plan", "due_at": _iso(_now() + timedelta(days=5)),
                                         "subtasks": ["Book train", "Pack"]}).json()
    assert t1["project"]["name"] == "University" and t1["is_overdue"]
    assert [s["title"] for s in t3["subtasks"]] == ["Book train", "Pack"]
    ids = lambda r: [t["id"] for t in r.json()]
    assert ids(client.get("/api/tasks", params={"view": "inbox"})) == sorted([t2["id"], t3["id"]]) or \
        set(ids(client.get("/api/tasks", params={"view": "inbox"}))) == {t2["id"], t3["id"]}
    assert ids(client.get("/api/tasks", params={"view": "today", "sort": "smart"})) == [t1["id"]]
    assert ids(client.get("/api/tasks", params={"view": "upcoming"})) == [t3["id"]]
    assert ids(client.get("/api/tasks", params={"project_id": uni["id"]})) == [t1["id"]]
    # search covers project name and tags
    assert ids(client.get("/api/tasks", params={"q": "universi"})) == [t1["id"]]
    assert ids(client.get("/api/tasks", params={"q": "writing"})) == [t1["id"]]
    assert ids(client.get("/api/tasks", params={"tag": "writing"})) == [t1["id"]]
    ov = client.get("/api/tasks/overview").json()
    assert ov["counts"] == {"inbox": 2, "today": 1, "upcoming": 1, "all": 3, "completed": 0}
    assert ov["overdue"] == 1 and ov["high_priority_today"] == 1 and ov["greeting"].startswith("Good")
    # complete → Completed view; counts update
    client.post(f"/api/tasks/{t2['id']}/complete")
    assert ids(client.get("/api/tasks", params={"view": "completed"})) == [t2["id"]]
    assert client.get("/api/tasks/overview").json()["done_today"] == 1
    # rename, reorder, project counts
    assert client.patch(f"/api/tasks/projects/{uni['id']}", json={"name": "School"}).json()["name"] == "School"
    client.post("/api/tasks/reorder", json={"ids": [t3["id"], t1["id"]]})
    assert ids(client.get("/api/tasks", params={"view": "all", "sort": "position"}))[:2] == [t3["id"], t1["id"]]
    assert client.get("/api/tasks/projects").json()[0]["open_count"] == 1


def test_date_only_due_is_not_overdue_until_day_ends(client):
    from app.db.session import SessionLocal
    from app.services.common import local_today, user_tz
    with SessionLocal() as db:
        tz = user_tz(db)
    midnight = datetime.combine(local_today(tz), datetime.min.time(), tzinfo=tz)
    t = client.post("/api/tasks", json={"title": "Anytime today", "due_at": _iso(midnight),
                                        "due_has_time": False}).json()
    assert not t["is_overdue"]
    assert client.get("/api/tasks", params={"status": "overdue"}).json() == []
    assert client.get("/api/tasks/overview").json()["overdue"] == 0


def test_delete_project_keep_or_delete_tasks(client):
    p = client.post("/api/tasks/projects", json={"name": "Home"}).json()
    a = client.post("/api/tasks", json={"title": "Clean", "project_id": p["id"]}).json()
    assert client.delete(f"/api/tasks/projects/{p['id']}").json() == {"tasks": 1}
    assert client.get(f"/api/tasks/{a['id']}").json()["project_id"] is None  # kept, moved to Inbox
    p2 = client.post("/api/tasks/projects", json={"name": "Old"}).json()
    b = client.post("/api/tasks", json={"title": "Gone", "project_id": p2["id"]}).json()
    client.delete(f"/api/tasks/projects/{p2['id']}", params={"delete_tasks": "true"})
    assert client.get(f"/api/tasks/{b['id']}").status_code == 404


def test_subtasks_complete_and_reopen_parent(client):
    t = client.post("/api/tasks", json={"title": "Report", "subtasks": ["Outline", "Draft"]}).json()
    t = client.post(f"/api/tasks/{t['id']}/subtasks", json={"titles": ["Proofread"]}).json()
    s = t["subtasks"]
    assert len(s) == 3
    for sub in s[:2]:
        t = client.patch(f"/api/tasks/{t['id']}/subtasks/{sub['id']}", json={"done": True}).json()
    assert t["status"] != "completed"
    t = client.patch(f"/api/tasks/{t['id']}/subtasks/{s[2]['id']}", json={"done": True}).json()
    assert t["status"] == "completed" and t["completed_at"]  # last step done → task done
    t = client.patch(f"/api/tasks/{t['id']}/subtasks/{s[0]['id']}", json={"done": False}).json()
    assert t["status"] == "not_started" and t["completed_at"] is None  # reopened
    t = client.patch(f"/api/tasks/{t['id']}/subtasks/{s[0]['id']}", json={"title": "Outline v2"}).json()
    t = client.delete(f"/api/tasks/{t['id']}/subtasks/{s[1]['id']}").json()
    assert [x["title"] for x in t["subtasks"]] == ["Outline v2", "Proofread"]


def test_repeat_spawns_next_occurrence(client):
    due = _now() + timedelta(hours=2)
    t = client.post("/api/tasks", json={"title": "Water plants", "due_at": _iso(due), "repeat": "weekly",
                                        "subtasks": ["Balcony"]}).json()
    client.post(f"/api/tasks/{t['id']}/subtasks", json={"titles": []}) if False else None
    done = client.post(f"/api/tasks/{t['id']}/complete").json()
    assert done["repeat"] is None
    open_ = client.get("/api/tasks", params={"status": "open"}).json()
    assert len(open_) == 1 and open_[0]["repeat"] == "weekly" and not open_[0]["subtasks"][0]["done"]
    assert abs((datetime.fromisoformat(open_[0]["due_at"]) - due).total_seconds() - 7 * 86400) < 2
    # completing twice (reopen + complete) doesn't spawn more
    client.post(f"/api/tasks/{t['id']}/reopen")
    client.post(f"/api/tasks/{t['id']}/complete")
    assert len(client.get("/api/tasks", params={"status": "open"}).json()) == 1
    from app.services.tasks import next_due
    jan31 = datetime(2027, 1, 31, 9, tzinfo=UTC)
    assert next_due(jan31, "monthly") == datetime(2027, 2, 28, 9, tzinfo=UTC)
    assert next_due(datetime(2026, 12, 4, tzinfo=UTC), "weekdays").weekday() == 0  # Fri → Mon


def test_delete_undo_and_duplicate(client):
    t = client.post("/api/tasks", json={"title": "Keep me", "subtasks": ["a"], "tags": ["x"]}).json()
    dup = client.post(f"/api/tasks/{t['id']}/duplicate").json()
    assert dup["title"] == "Keep me (copy)" and dup["subtasks"][0]["title"] == "a" and dup["id"] != t["id"]
    rid = client.delete(f"/api/tasks/{t['id']}").json()["restore_id"]
    assert client.get(f"/api/tasks/{t['id']}").status_code == 404
    back = client.post(f"/api/tasks/restore/{rid}").json()
    assert back["title"] == "Keep me" and back["tags"] == ["x"] and back["subtasks"][0]["title"] == "a"
    assert client.post(f"/api/tasks/restore/{rid}").status_code == 404  # only once


def test_quick_add_parses_natural_language(client):
    client.post("/api/tasks/projects", json={"name": "University"})
    r = client.post("/api/tasks/parse", json={"text": "Finance homework tomorrow 5pm !high #university"}).json()
    assert r["title"] == "Finance homework" and r["priority"] == "high" and r["project"] == "University"
    assert r["due_at"] and r["due_has_time"] is None
    t = client.post("/api/tasks/quick", json={"text": "Pay rent every month #bills !!"}).json()
    assert t["title"] == "Pay rent" and t["repeat"] == "monthly" and t["tags"] == ["bills"]
    assert t["priority"] == "urgent" and t["due_has_time"] is False
    t = client.post("/api/tasks/quick", json={"text": "Buy milk"}).json()
    assert t["title"] == "Buy milk" and t["due_at"] is None and t["project_id"] is None


def test_category_migration(client):
    from app.db.models import Task
    from app.db.session import SessionLocal
    from app.services import tasks as svc
    with SessionLocal() as db:
        db.add_all([Task(title="Dishes", category="home"), Task(title="Vacuum", category="Home"),
                    Task(title="Loose")])
        db.commit()
        db.delete(db.get(__import__("app.db.models", fromlist=["Setting"]).Setting, "tasks_projects_migrated")) \
            if db.get(__import__("app.db.models", fromlist=["Setting"]).Setting, "tasks_projects_migrated") else None
        db.commit()
        assert svc.migrate_categories(db) == 2
        assert svc.migrate_categories(db) == 0  # only once
    ps = client.get("/api/tasks/projects").json()
    assert [p["name"] for p in ps] == ["Home"] and ps[0]["open_count"] == 2


def test_reminders(client):
    from app.db.session import SessionLocal
    from app.services import notifications
    t = client.post("/api/tasks", json={"title": "Call dentist", "due_at": _iso(_now() + timedelta(minutes=20)),
                                        "remind_minutes": 30}).json()
    client.post("/api/tasks", json={"title": "Later", "due_at": _iso(_now() + timedelta(hours=5)),
                                    "remind_minutes": 30})
    with SessionLocal() as db:
        notifications.scan(db)
        notifications.scan(db)
    feed = client.get("/api/notifications").json()
    items = feed["items"] if isinstance(feed, dict) else feed
    rem = [n for n in items if n["kind"] == "task_reminder"]
    assert len(rem) == 1 and "Call dentist" in rem[0]["title"]
    assert t["remind_minutes"] == 30


def test_ai_helpers(client):
    llm = client.app.state.llm
    t = client.post("/api/tasks", json={"title": "Write lab report", "due_at": _iso(_now() + timedelta(hours=10))}).json()
    llm.script = ['{"steps": ["Collect data", "Write methods", "Write lab report", "Proofread"]}']
    steps = client.post(f"/api/tasks/{t['id']}/suggest-subtasks").json()["steps"]
    assert steps == ["Collect data", "Write methods", "Proofread"]  # title echo dropped; nothing saved
    assert client.get(f"/api/tasks/{t['id']}").json()["subtasks"] == []
    llm.script = ['{"priority": "normal", "reason": "Plenty of time."}']
    assert client.post(f"/api/tasks/{t['id']}/suggest-priority").json()["priority"] == "medium"
    llm.fail = "Ollama isn't running"
    r = client.post(f"/api/tasks/{t['id']}/suggest-priority").json()
    assert r["source"] == "rules" and r["priority"] == "high"  # due within a day
    assert client.post(f"/api/tasks/{t['id']}/suggest-subtasks").status_code == 503
    llm.fail = None
    client.post("/api/tasks", json={"title": "Urgent thing", "priority": "urgent", "estimated_minutes": 30})
    nxt = client.get("/api/tasks/what-next").json()
    assert nxt["title"] == "Urgent thing" and "urgent" in nxt["reason"]
    plan = client.get("/api/tasks/plan-day").json()
    assert "summary" in plan and isinstance(plan["blocks"], list)


def test_chat_creates_task_in_project_with_subtasks(client):
    [a] = propose(client, "add a task to finish the poster for university tomorrow with steps",
                  [("create_task", {"title": "Finish poster", "project": "University", "due": "2027-01-05T00:00",
                                    "date_only": True, "subtasks": ["Sketch", "Print"], "repeat": "weekly"})])
    assert "in University" in a["summary"] and "2 subtasks" in a["summary"] and "Tue Jan 5" in a["summary"]
    confirm(client, a)
    t = client.get("/api/tasks").json()[0]
    assert t["project"]["name"] == "University" and t["due_has_time"] is False and len(t["subtasks"]) == 2
    [a] = propose(client, "add a proofread step to the poster task",
                  [("add_subtasks", {"task_id": t["id"], "subtasks": ["Proofread"]})])
    confirm(client, a)
    assert len(client.get(f"/api/tasks/{t['id']}").json()["subtasks"]) == 3
    [a] = propose(client, "move the poster task to my inbox", [("update_task", {"task_id": t["id"], "project": "Inbox"})])
    confirm(client, a)
    assert client.get(f"/api/tasks/{t['id']}").json()["project_id"] is None
