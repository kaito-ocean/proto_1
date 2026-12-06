"""In-memory imitation of Google OAuth + Calendar API v3, enough to test proto_1 without a real account.

Covers: token exchange (PKCE checked), refresh, revoke, calendarList, events list (pagination,
singleEvents expansion of simple RRULEs, syncToken incremental sync incl. 410), get/insert/patch/delete
(incl. instances of recurring events), freeBusy, rate limiting and server errors.
"""

import base64
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx

UTC = timezone.utc
CLIENT_JSON = json.dumps({"installed": {
    "client_id": "1234-abc.apps.googleusercontent.com", "project_id": "test", "client_secret": "test-secret",
    "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token",
    "redirect_uris": ["http://localhost"]}})
ALL_SCOPES = ("https://www.googleapis.com/auth/calendar.events "
              "https://www.googleapis.com/auth/calendar.calendarlist.readonly "
              "https://www.googleapis.com/auth/calendar.freebusy")


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class FakeGoogle:
    def __init__(self):
        self.codes: dict[str, dict] = {}
        self.refresh_tokens: set[str] = set()
        self.access_tokens: set[str] = set()
        self.revoked: list[str] = []
        self.refresh_count = 0
        self.calendars: dict[str, dict] = {}
        self.events: dict[str, dict[str, dict]] = {}  # calendar id -> event id -> event (masters + exceptions)
        self.version = 0
        self.invalid_sync_tokens: set[str] = set()
        self.fail_next: list[int] = []  # status codes to return for the next API calls (429, 403, 500…)
        self.calls: list[tuple[str, str]] = []
        self.inserts: list[dict] = []
        self.add_calendar("me@example.com", "Personal", primary=True)

    # ---------- setup helpers ----------

    def add_calendar(self, cid: str, name: str, primary=False, role="owner", selected=True, color="#4285f4"):
        self.calendars[cid] = {"kind": "calendar#calendarListEntry", "id": cid, "summary": name, "primary": primary,
                               "accessRole": role, "selected": selected, "backgroundColor": color,
                               "timeZone": "America/New_York"}
        self.events.setdefault(cid, {})

    def add_event(self, cid: str, title: str, start: datetime, end: datetime, **extra) -> dict:
        self.version += 1
        eid = extra.pop("id", uuid.uuid4().hex)
        ev = {"kind": "calendar#event", "id": eid, "status": "confirmed", "summary": title,
              "start": {"dateTime": iso(start)}, "end": {"dateTime": iso(end)}, "updated": iso(datetime.now(UTC)),
              "etag": f'"{self.version}"', "_v": self.version, "htmlLink": f"https://calendar.google.com/e/{eid}", **extra}
        self.events[cid][eid] = ev
        return ev

    def add_all_day(self, cid: str, title: str, day: str, **extra) -> dict:
        self.version += 1
        eid = uuid.uuid4().hex
        d = datetime.fromisoformat(day)
        ev = {"kind": "calendar#event", "id": eid, "status": "confirmed", "summary": title,
              "start": {"date": day}, "end": {"date": (d + timedelta(days=1)).date().isoformat()},
              "updated": iso(datetime.now(UTC)), "etag": f'"{self.version}"', "_v": self.version, **extra}
        self.events[cid][eid] = ev
        return ev

    def authorize(self, auth_url: str, scopes: str = ALL_SCOPES) -> tuple[str, str]:
        """Simulate the user approving in the browser. Returns (state, code)."""
        q = {k: v[0] for k, v in parse_qs(urlparse(auth_url).query).items()}
        code = "code-" + uuid.uuid4().hex[:8]
        self.codes[code] = {"challenge": q["code_challenge"], "redirect_uri": q["redirect_uri"], "scopes": scopes}
        return q["state"], code

    # ---------- transport ----------

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, req: httpx.Request) -> httpx.Response:
        host, path, method = req.url.host, req.url.path, req.method
        self.calls.append((method, path))
        if host == "oauth2.googleapis.com":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            return self._token(path, form)
        if self.fail_next:
            code = self.fail_next.pop(0)
            reason = {403: "rateLimitExceeded", 429: "rateLimitExceeded"}.get(code, "backendError")
            return httpx.Response(code, headers={"Retry-After": "0"},
                                  json={"error": {"code": code, "message": reason, "errors": [{"reason": reason}]}})
        auth = req.headers.get("Authorization", "")
        if auth.removeprefix("Bearer ") not in self.access_tokens:
            return httpx.Response(401, json={"error": {"code": 401, "message": "Invalid Credentials"}})
        path = path.removeprefix("/calendar/v3")
        q = {k: v[-1] for k, v in parse_qs(req.url.query.decode()).items()}
        body = json.loads(req.content) if req.content else {}
        if path == "/users/me/calendarList":
            return httpx.Response(200, json={"items": list(self.calendars.values())})
        if path == "/freeBusy" and method == "POST":
            return self._freebusy(body)
        m = re.fullmatch(r"/calendars/([^/]+)/events/([^/]+)/instances", path)
        if m and method == "GET":
            cid, sid = m.group(1).replace("%40", "@"), m.group(2)
            inst = [i for i in self._expand(cid) if i.get("recurringEventId") == sid and i["status"] != "cancelled"]
            if not inst and sid not in self.events.get(cid, {}):
                return self._404()
            return httpx.Response(200, json={"items": [self._public(i) for i in inst]})
        m = re.fullmatch(r"/calendars/([^/]+)/events(?:/([^/]+))?", path)
        if m:
            cid = m.group(1).replace("%40", "@")
            if cid not in self.events:
                return httpx.Response(404, json={"error": {"code": 404, "message": "Not Found"}})
            eid = m.group(2)
            if eid is None and method == "GET":
                return self._list(cid, q)
            if eid is None and method == "POST":
                return self._insert(cid, body, q)
            if method == "GET":
                ev = self._find(cid, eid)
                return httpx.Response(200, json=self._public(ev)) if ev else self._404()
            if method == "PATCH":
                return self._patch(cid, eid, body)
            if method == "DELETE":
                return self._delete(cid, eid)
        return httpx.Response(400, json={"error": {"code": 400, "message": f"no route {method} {path}"}})

    # ---------- oauth ----------

    def _token(self, path: str, form: dict) -> httpx.Response:
        if path == "/revoke":
            self.revoked.append(form.get("token", ""))
            self.refresh_tokens.discard(form.get("token", ""))
            return httpx.Response(200, json={})
        if form.get("client_secret") != "test-secret":
            return httpx.Response(401, json={"error": "invalid_client"})
        if form["grant_type"] == "authorization_code":
            c = self.codes.pop(form.get("code", ""), None)
            if c is None:
                return httpx.Response(400, json={"error": "invalid_grant"})
            verifier = form.get("code_verifier", "")
            calc = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if calc != c["challenge"] or form.get("redirect_uri") != c["redirect_uri"]:
                return httpx.Response(400, json={"error": "invalid_grant"})
            rt = "rt-" + uuid.uuid4().hex
            self.refresh_tokens.add(rt)
            return httpx.Response(200, json=self._access(c["scopes"]) | {"refresh_token": rt})
        if form["grant_type"] == "refresh_token":
            self.refresh_count += 1
            if form.get("refresh_token") not in self.refresh_tokens:
                return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Token has been expired or revoked."})
            return httpx.Response(200, json=self._access(ALL_SCOPES))
        return httpx.Response(400, json={"error": "unsupported_grant_type"})

    def _access(self, scopes: str) -> dict:
        at = "at-" + uuid.uuid4().hex
        self.access_tokens.add(at)
        return {"access_token": at, "expires_in": 3599, "scope": scopes, "token_type": "Bearer"}

    def expire_access_tokens(self):
        self.access_tokens.clear()

    def revoke_all(self):
        self.refresh_tokens.clear()
        self.access_tokens.clear()

    # ---------- events ----------

    def _404(self):
        return httpx.Response(404, json={"error": {"code": 404, "message": "Not Found"}})

    def _find(self, cid, eid):
        if eid in self.events[cid]:
            return self.events[cid][eid]
        for inst in self._expand(cid):  # instance of a recurring event
            if inst["id"] == eid:
                return inst
        return None

    @staticmethod
    def _public(ev: dict) -> dict:
        return {k: v for k, v in ev.items() if not k.startswith("_")}

    def _expand(self, cid) -> list[dict]:
        """Expand simple RRULEs (FREQ=DAILY|WEEKLY;COUNT=n) into instances, applying exceptions."""
        out = []
        evs = self.events[cid]
        for ev in evs.values():
            if ev.get("recurringEventId"):
                continue  # exception rows are merged below
            rule = next((r for r in ev.get("recurrence", []) if r.startswith("RRULE:")), None)
            if not rule:
                out.append(ev)
                continue
            parts = dict(p.split("=") for p in rule[6:].split(";"))
            step = {"DAILY": 1, "WEEKLY": 7}[parts["FREQ"]]
            count = int(parts.get("COUNT", "10"))
            s, e = parse(ev["start"]["dateTime"]), parse(ev["end"]["dateTime"])
            for i in range(count):
                st = s + timedelta(days=step * i)
                iid = f"{ev['id']}_{st.strftime('%Y%m%dT%H%M%SZ')}"
                exc = evs.get(iid)
                inst = exc or {**{k: v for k, v in ev.items() if k != "recurrence"}, "id": iid,
                               "recurringEventId": ev["id"], "originalStartTime": {"dateTime": iso(st)},
                               "start": {"dateTime": iso(st)}, "end": {"dateTime": iso(st + (e - s))}}
                if ev["status"] == "cancelled":
                    inst = {**inst, "status": "cancelled", "_v": ev["_v"]}
                out.append(inst)
        return out

    def _list(self, cid, q) -> httpx.Response:
        if q.get("syncToken") and any(k in q for k in ("timeMin", "timeMax", "q", "orderBy", "updatedMin")):
            return httpx.Response(400, json={"error": {"code": 400, "message": "syncToken can't be combined with filters"}})
        since = None
        if q.get("syncToken"):
            if q["syncToken"] in self.invalid_sync_tokens:
                return httpx.Response(410, json={"error": {"code": 410, "message": "Sync token is no longer valid"}})
            since = int(q["syncToken"].split("-")[-1])
        items = self._expand(cid) if q.get("singleEvents") == "true" else list(self.events[cid].values())
        if since is None:
            items = [i for i in items if i["status"] != "cancelled"]
            if q.get("timeMin"):
                tmin = parse(q["timeMin"])
                items = [i for i in items if "date" in i["end"] or parse(i["end"]["dateTime"]) > tmin]
        else:
            items = [i for i in items if i.get("_v", 0) > since]
        items.sort(key=lambda i: i["start"].get("dateTime") or i["start"].get("date"))
        size = int(q.get("maxResults", 250))
        offset = int(q.get("pageToken", "0"))
        page = items[offset:offset + size]
        resp = {"items": [self._public(i) for i in page]}
        if offset + size < len(items):
            resp["nextPageToken"] = str(offset + size)
        else:
            resp["nextSyncToken"] = f"sync-{cid}-{self.version}"
        return httpx.Response(200, json=resp)

    def _insert(self, cid, body, q) -> httpx.Response:
        eid = body.get("id") or uuid.uuid4().hex
        if eid in self.events[cid]:
            return httpx.Response(409, json={"error": {"code": 409, "message": "The requested identifier already exists."}})
        if not re.fullmatch(r"[a-v0-9]{5,1024}", eid):
            return httpx.Response(400, json={"error": {"code": 400, "message": "Invalid resource id value."}})
        self.inserts.append({"body": body, "sendUpdates": q.get("sendUpdates")})
        start, end = body["start"], body["end"]
        self.version += 1
        ev = {"kind": "calendar#event", "id": eid, "status": "confirmed", "updated": iso(datetime.now(UTC)),
              "etag": f'"{self.version}"', "_v": self.version, "htmlLink": f"https://calendar.google.com/e/{eid}",
              **{k: v for k, v in body.items() if k != "id"}, "start": start, "end": end}
        if "dateTime" in start:  # normalise to UTC like Google does in responses (with timeZone kept)
            ev["start"] = {"dateTime": iso(parse(start["dateTime"])), "timeZone": start.get("timeZone")}
            ev["end"] = {"dateTime": iso(parse(end["dateTime"])), "timeZone": end.get("timeZone")}
        self.events[cid][eid] = ev
        return httpx.Response(200, json=self._public(ev))

    def _patch(self, cid, eid, body) -> httpx.Response:
        ev = self._find(cid, eid)
        if ev is None:
            return self._404()
        self.version += 1
        new = {**ev, **body, "_v": self.version, "etag": f'"{self.version}"', "updated": iso(datetime.now(UTC))}
        for k in ("start", "end"):
            if k in body and "dateTime" in body[k]:
                new[k] = {"dateTime": iso(parse(body[k]["dateTime"])), "timeZone": body[k].get("timeZone")}
        self.events[cid][eid] = new  # an instance id becomes an exception row
        return httpx.Response(200, json=self._public(new))

    def _delete(self, cid, eid) -> httpx.Response:
        ev = self._find(cid, eid)
        if ev is None or ev.get("status") == "cancelled":
            return httpx.Response(410, json={"error": {"code": 410, "message": "Resource has been deleted"}})
        self.version += 1
        self.events[cid][eid] = {**ev, "status": "cancelled", "_v": self.version}
        return httpx.Response(204)

    def _freebusy(self, body) -> httpx.Response:
        tmin, tmax = parse(body["timeMin"]), parse(body["timeMax"])
        out = {}
        for item in body.get("items", []):
            cid = item["id"]
            if cid == "primary":
                cid = next(c for c, v in self.calendars.items() if v.get("primary"))
            if cid not in self.events:
                out[cid] = {"errors": [{"domain": "global", "reason": "notFound"}], "busy": []}
                continue
            busy = []
            for ev in self._expand(cid):
                if ev["status"] == "cancelled" or ev.get("transparency") == "transparent" or "dateTime" not in ev["start"]:
                    continue
                s, e = parse(ev["start"]["dateTime"]), parse(ev["end"]["dateTime"])
                if s < tmax and e > tmin:
                    busy.append({"start": iso(max(s, tmin)), "end": iso(min(e, tmax))})
            out[cid] = {"busy": sorted(busy, key=lambda b: b["start"])}
        return httpx.Response(200, json={"kind": "calendar#freeBusy", "calendars": out})
