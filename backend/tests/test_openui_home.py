""""Dashboard (OpenUI)": the native Dashboard rebuilt as an OpenUI page, fed by two page-only reads."""

import re
from pathlib import Path

PROGRAMS = Path(__file__).parents[2] / "web" / "src" / "pages" / "programs.ts"


def _top_keys(obj: str) -> set[str]:
    """Top-level keys of an OpenUI Lang object literal like {a: 1, b: {c: 2}, d: []}."""
    keys, depth, i = set(), 0, 0
    while i < len(obj):
        ch = obj[i]
        if ch == '"':
            i = obj.index('"', i + 1)
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
        elif depth == 1:
            m = re.match(r"\s*(\w+):", obj[i:]) if obj[i - 1] in "{, " else None
            if m:
                keys.add(m.group(1))
                i += m.end() - 1
        i += 1
    return keys


def _defaults(name: str) -> set[str]:
    m = re.search(rf"const {name} = `(\{{.*?\}})`;", PROGRAMS.read_text())
    return _top_keys(m.group(1))


def read(c, name, **args):
    return c.post(f"/api/openui-web/page-reads/{name}", json=args)


def test_home_matches_the_page_and_shows_real_data(client):
    h = client.post("/api/habits", json={"name": "Read", "frequency": "daily"}).json()
    client.post("/api/goals", json={"title": "Run 5k", "progress": 0.4})
    t = client.post("/api/tasks", json={"title": "Call Sam", "priority": "urgent"}).json()
    r = read(client, "home")
    assert r.status_code == 200, r.text
    home = r.json()
    assert set(home) == _defaults("homeDefaults")  # the page's empty defaults name every field, no more
    assert home["habits"] == "0/1" and home["habit_list"][0]["name"] == "Read"
    assert [p["title"] for p in home["priorities"]] == ["Call Sam"]
    assert home["goals"][0] == {"id": home["goals"][0]["id"], "title": "Run 5k", "percent": 40,
                                "status": "On track", "left": ""}
    assert set(home["weather"]) == {"ok", "title", "detail", "place", "message"}  # a note, never an error

    client.post(f"/api/openui-web/data/toggle_habit", json={"id": h["id"]})
    assert read(client, "home").json()["habits"] == "1/1"
    assert client.post("/api/openui-web/page-actions/start_task", json={"id": t["id"]}).json()["ok"]
    assert read(client, "home").json()["next"]["running"] is True


def test_productivity_ranges(client):
    client.post("/api/tasks", json={"title": "Essay", "priority": "high"})
    for days in (7, 30, 90):
        p = read(client, "home_productivity", days=days).json()
        assert set(p) == _defaults("prodDefaults")
        assert p["days"] == days and len(p["task_labels"]) == days
    p = read(client, "home_productivity", days="12").json()
    assert p["days"] == 7  # not one of the native ranges: the default
    assert p["open_count"] == 1 and p["open_labels"] == ["High"]


def test_unknown_page_read(client):
    assert read(client, "nope").status_code == 404
