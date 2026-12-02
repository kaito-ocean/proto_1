"""Video library: links, intent, metadata, thumbnails, classification, duplicates, chat/Telegram flow and the API."""

import json

import httpx
import pytest

from app.services import videos

VID = "dQw4w9WgXcQ"
VID2 = "9bZkp7q19f0"
PRIVATE = "AAAAAAAAAAA"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 4000


def handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "youtube.com/oembed" in url:
        if PRIVATE in url:
            return httpx.Response(401)
        title = "How Neural Networks Actually Work" if VID in url else "The History of the Roman Empire"
        return httpx.Response(200, json={"title": title, "author_name": "Explainer Channel",
                                         "author_url": "https://www.youtube.com/@explainer",
                                         "thumbnail_url": f"https://i.ytimg.com/vi/{VID}/hqdefault.jpg"})
    if "i.ytimg.com" in url:
        return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
    return httpx.Response(404)


@pytest.fixture
def c(client, tmp_path):
    videos.TRANSPORT = httpx.MockTransport(handler)
    videos.THUMB_DIR = tmp_path / "videos"
    yield client
    videos.TRANSPORT = None


def _events(r):
    return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]


def _say(c, conv, text):
    ev = _events(c.post(f"/api/conversations/{conv}/messages", json={"content": text}))
    return "".join(e.get("content", "") for e in ev if e["type"] == "delta")


def test_links_and_intent():
    for u in (f"https://www.youtube.com/watch?v={VID}&t=30", f"https://youtu.be/{VID}?si=x",
              f"https://youtube.com/shorts/{VID}", f"https://m.youtube.com/watch?v={VID}",
              f"https://www.youtube.com/embed/{VID}", f"https://music.youtube.com/watch?v={VID}"):
        assert videos.youtube_id(u) == VID, u
    for u in ("https://vimeo.com/123", "https://www.youtube.com/@channel", "https://youtube.com/watch?v=short",
              "https://evil.com/watch?v=dQw4w9WgXcQ"):
        assert videos.youtube_id(u) is None, u
    yes = ["Save this video for later: x", "Add this to my watchlist: x", "I want to watch this later: x",
           "Save this YouTube video.", "Put this video in my library.", "pls save this vid", "watch later x"]
    no = ["https://youtu.be/x", "what is this video about https://youtu.be/x", "don't save this video",
          "I watched a video yesterday", "summarize this youtube video"]
    assert all(videos.wants_to_save(t) for t in yes), [t for t in yes if not videos.wants_to_save(t)]
    assert not any(videos.wants_to_save(t) for t in no), [t for t in no if videos.wants_to_save(t)]
    assert videos.wants_undo("undo") and videos.wants_undo("remove that video") and not videos.wants_undo("undo my task")


def test_save_from_chat_classifies_and_keeps_original_url(c, tmp_path):
    llm = c.app.state.llm
    llm.script = ['{"topic": "Technology", "subtopic": "AI"}']
    conv = c.post("/api/conversations", json={}).json()["id"]
    url = f"https://youtu.be/{VID}?si=abc"
    reply = _say(c, conv, f"Save this video to watch for later: {url}")
    assert "Saved to your Video library under **Technology → AI**" in reply and "How Neural Networks" in reply
    lib = c.get("/api/videos").json()
    assert len(lib) == 1 and lib[0]["url"] == url and lib[0]["channel"] == "Explainer Channel"
    assert lib[0]["topic"] == "Technology" and lib[0]["subtopic"] == "AI" and lib[0]["added_via"] == "chat"
    assert lib[0]["has_thumbnail"] and (tmp_path / "videos" / f"{VID}.jpg").read_bytes() == JPEG
    assert c.get(f"/api/videos/{lib[0]['id']}/thumbnail").content == JPEG
    # same video again (different link form): no duplicate
    reply = _say(c, conv, f"add this to my watchlist https://www.youtube.com/watch?v={VID}")
    assert "already in your Video library" in reply and len(c.get("/api/videos").json()) == 1
    # a bare link isn't saved; the normal assistant answers instead
    llm.script = ["It's a video about neural networks."]
    assert "Saved" not in _say(c, conv, f"https://youtu.be/{VID2}")
    assert len(c.get("/api/videos").json()) == 1
    # "save this video" right after the link uses the earlier link
    llm.script = ['{"topic": "History", "subtopic": "Roman Empire"}']
    reply = _say(c, conv, "Save this YouTube video.")
    assert "History → Roman Empire" in reply and len(c.get("/api/videos").json()) == 2
    # undo removes the last one saved from chat
    assert "Removed" in _say(c, conv, "undo") and len(c.get("/api/videos").json()) == 1
    cats = c.get("/api/videos/categories").json()
    tech = next(x for x in cats if x["name"] == "Technology")
    assert tech["count"] == 1 and tech["subtopics"][0]["name"] == "AI" and cats[-1]["name"] == "Other"
    assert any(x["name"] == "History" and x["subtopics"][0]["name"] == "Roman Empire" for x in cats)  # AI-created


def test_failures_are_handled(c):
    llm = c.app.state.llm
    conv = c.post("/api/conversations", json={}).json()["id"]
    assert "Only YouTube" in _say(c, conv, "save this video for later https://vimeo.com/12345")
    conv2 = c.post("/api/conversations", json={}).json()["id"]
    assert "Send me the YouTube link" in _say(c, conv2, "please save this video for later")
    # AI unavailable → Other, with a clear note
    llm.fail = "Ollama isn't running"
    reply = _say(c, conv, f"save this video https://youtu.be/{VID}")
    assert "under **Other**" in reply and "couldn't sort it" in reply
    llm.fail = None
    # private video: saved with what we have, no thumbnail, title from the message
    llm.script = ['not json at all']
    reply = _say(c, conv, f"save this video for later: Cool robot demo https://youtu.be/{PRIVATE}")
    v = next(x for x in c.get("/api/videos").json() if PRIVATE in x["url"])
    assert v["metadata_status"] == "private" and not v["has_thumbnail"] and "robot" in v["title"].lower()
    assert "private or restricted" in reply and v["topic"] == "Other"
    # network down entirely
    videos.TRANSPORT = httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("offline")))
    llm.script = ['{"topic": "Music"}']
    r = c.post("/api/videos", json={"url": f"https://youtu.be/{VID2}"}).json()
    assert r["created"] and r["video"]["metadata_status"] == "unavailable" and r["label"] == "Music"
    assert c.post("/api/videos", json={"url": "not a link"}).status_code == 422
    assert "**" not in r["message"]
    # back online: Refresh Details fills in the title, channel and thumbnail
    videos.TRANSPORT = httpx.MockTransport(handler)
    fresh = c.post(f"/api/videos/{r['video']['id']}/refresh").json()
    assert fresh["metadata_status"] == "ok" and fresh["channel"] == "Explainer Channel" and fresh["has_thumbnail"]


def test_library_api_edit_watch_categories(c):
    llm = c.app.state.llm
    llm.script = ['{"topic": "Artificial Intelligence", "subtopic": null}']
    v = c.post("/api/videos", json={"url": f"https://www.youtube.com/watch?v={VID}"}).json()["video"]
    assert v["topic"] == "Artificial Intelligence" and v["subtopic"] is None
    assert c.post("/api/videos", json={"url": f"https://youtu.be/{VID}"}).status_code == 200  # existing, not created
    w = c.patch(f"/api/videos/{v['id']}", json={"watched": True}).json()
    assert w["watched"] and w["watched_at"]
    assert c.get("/api/videos", params={"watched": "false"}).json() == []
    m = c.patch(f"/api/videos/{v['id']}", json={"topic": "Science", "subtopic": "Neuroscience"}).json()
    assert (m["topic"], m["subtopic"], m["classified_by"]) == ("Science", "Neuroscience", "user")
    cats = c.get("/api/videos/categories").json()
    sci = next(x for x in cats if x["name"] == "Science")
    assert c.get("/api/videos", params={"topic_id": sci["id"]}).json()[0]["id"] == v["id"]
    assert c.get("/api/videos", params={"q": "neural"}).json()[0]["id"] == v["id"]
    # rename, merge, delete topics; videos are never lost
    sub = sci["subtopics"][0]
    assert c.patch(f"/api/videos/categories/{sub['id']}", json={"name": "Brain Science"}).json()["name"] == "Brain Science"
    tech = next(x for x in cats if x["name"] == "Technology")
    c.patch(f"/api/videos/categories/{sci['id']}", json={"merge_into": tech["id"]})
    assert c.get(f"/api/videos").json()[0]["topic"] == "Technology"
    assert c.delete(f"/api/videos/categories/{tech['id']}").status_code == 204
    assert c.get("/api/videos").json()[0]["topic"] == "Other"
    other = next(x for x in c.get("/api/videos/categories").json() if x["name"] == "Other")
    assert c.delete(f"/api/videos/categories/{other['id']}").status_code == 422
    # sort with AI again
    llm.script = ['{"topic": "Artificial Intelligence", "subtopic": "Neural Networks"}']
    r = c.post(f"/api/videos/{v['id']}/classify").json()
    assert r["label"] == "Artificial Intelligence → Neural Networks"
    assert c.delete(f"/api/videos/{v['id']}").status_code == 204 and c.get("/api/videos").json() == []


def test_telegram_owner_can_save(c):
    """Telegram goes through the same run_turn; the owner's saves are tagged 'telegram', guests can't save."""
    from app.ai.agent import run_turn
    from app.db.models import Conversation, Message
    from app.db.session import SessionLocal
    from app.security.rbac import Principal, Role
    from app.services.llm.base import ModelOptions
    llm = c.app.state.llm
    llm.script = ['{"topic": "History"}']

    def turn(principal, text):
        with SessionLocal() as db:
            conv = Conversation(title="tg", channel="telegram")
            db.add(conv)
            db.flush()
            m = Message(conversation_id=conv.id, role="user", content=text)
            db.add(m)
            db.commit()
            ids = conv.id, m.id

        async def go():
            return [e async for e in run_turn(conv_id=ids[0], user_msg_id=ids[1], llm=llm, notion_client=None,
                                              opts=ModelOptions(model="m", base_url="http://x"), principal=principal)]
        return c.portal.call(go)
    owner = Principal(role=Role.SUPER_USER, telegram_user_id=111, display="owner")
    ev = turn(owner, f"save this video for later https://youtu.be/{VID2}")
    assert any("Saved to your Video library under **History**" in (e.get("content") or "") for e in ev)
    assert c.get("/api/videos").json()[0]["added_via"] == "telegram"
    guest = Principal(role=Role.READ_ONLY, telegram_user_id=222, display="guest")
    llm.script = ["Sorry, I can't do that."]
    ev = turn(guest, f"save this video for later https://youtu.be/{VID}")
    assert not any("Saved to your Video library" in (e.get("content") or "") for e in ev)
    assert len(c.get("/api/videos").json()) == 1
