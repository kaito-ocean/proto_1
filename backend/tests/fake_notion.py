"""In-memory imitation of the Notion API (2025-09-03), enough for our client and sync code."""

import json
import re
import uuid

import httpx

GOOD_TOKEN = "ntn_" + "a" * 40


def _rt(text):
    return [{"type": "text", "text": {"content": text}, "plain_text": text}]


class FakeNotion:
    def __init__(self):
        self.data_sources: dict[str, dict] = {}
        self.pages: dict[str, dict] = {}
        self.blocks: dict[str, list[dict]] = {}
        self.calls: list[tuple[str, str]] = []
        self.rate_limit_next: int = 0  # respond 429 to the next N requests

    def add_data_source(self, title: str, properties: dict) -> str:
        ds_id = str(uuid.uuid4())
        props = {n: {"id": n[:4], "name": n, "type": t, t: ({"options": [{"name": o} for o in opts]} if opts else {})}
                 for n, (t, opts) in properties.items()}
        self.data_sources[ds_id] = {"object": "data_source", "id": ds_id, "title": _rt(title), "properties": props}
        return ds_id

    def add_page(self, title: str, parent: dict, markdown_blocks: list[dict] | None = None, title_prop="title") -> str:
        pid = str(uuid.uuid4())
        self.pages[pid] = {"object": "page", "id": pid, "parent": parent, "archived": False, "url": f"https://notion.so/{pid}",
                           "last_edited_time": "2026-11-26T00:00:00.000Z",
                           "properties": {title_prop: {"type": "title", "title": _rt(title)}}}
        self.blocks[pid] = list(markdown_blocks or [])
        return pid

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, req: httpx.Request) -> httpx.Response:
        path, method = req.url.path.removeprefix("/v1"), req.method
        self.calls.append((method, path))
        assert req.headers["Notion-Version"] == "2025-09-03"
        if req.headers.get("Authorization") != f"Bearer {GOOD_TOKEN}":
            return httpx.Response(401, json={"object": "error", "code": "unauthorized", "message": "API token is invalid."})
        if self.rate_limit_next:
            self.rate_limit_next -= 1
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"code": "rate_limited", "message": "slow down"})
        body = json.loads(req.content) if req.content else {}

        if path == "/users/me":
            return httpx.Response(200, json={"object": "user", "name": "proto_1", "bot": {"workspace_name": "My Workspace"}})
        if path == "/search":
            q = body.get("query", "").lower()
            kind = (body.get("filter") or {}).get("value")
            objs = [o for o in [*self.pages.values(), *self.data_sources.values()] if not o.get("archived")]
            objs = [o for o in objs if (not kind or o["object"] == kind) and q in self._title(o).lower()]
            return httpx.Response(200, json={"results": objs})
        if m := re.fullmatch(r"/data_sources/([\w-]+)", path):
            ds = self.data_sources.get(m[1])
            return httpx.Response(200, json=ds) if ds else self._404()
        if m := re.fullmatch(r"/data_sources/([\w-]+)/query", path):
            rows = [p for p in self.pages.values() if p["parent"].get("data_source_id") == m[1]]
            f = body.get("filter")
            if f and "title" in f:
                rows = [p for p in rows if self._title(p) == f["title"]["equals"]]
            return httpx.Response(200, json={"results": rows, "has_more": False})
        if path == "/pages" and method == "POST":
            parent = body["parent"]
            if parent.get("data_source_id") and parent["data_source_id"] not in self.data_sources:
                return self._404()
            pid = str(uuid.uuid4())
            self._check_props(parent, body["properties"])
            self.pages[pid] = {"object": "page", "id": pid, "parent": parent, "archived": False,
                               "url": f"https://notion.so/{pid}", "properties": self._stored(body["properties"])}
            self.blocks[pid] = body.get("children", [])
            assert len(self.blocks[pid]) <= 100
            return httpx.Response(200, json=self.pages[pid])
        if m := re.fullmatch(r"/pages/([\w-]+)", path):
            page = self.pages.get(m[1])
            if page is None:
                return self._404()
            if method == "PATCH":
                if page["archived"]:
                    return httpx.Response(400, json={"code": "validation_error", "message": "Can't edit block that is archived."})
                if "properties" in body:
                    self._check_props(page["parent"], body["properties"])
                    page["properties"].update(self._stored(body["properties"]))
                if "archived" in body:
                    page["archived"] = body["archived"]
            return httpx.Response(200, json=page)
        if m := re.fullmatch(r"/blocks/([\w-]+)/children", path):
            if m[1] not in self.blocks:
                return self._404()
            if method == "PATCH":
                assert len(body["children"]) <= 100
                for b in body["children"]:
                    b["id"] = str(uuid.uuid4())
                self.blocks[m[1]] += body["children"]
                return httpx.Response(200, json={"results": body["children"]})
            for b in self.blocks[m[1]]:
                b.setdefault("id", str(uuid.uuid4()))
            return httpx.Response(200, json={"results": self.blocks[m[1]], "has_more": False})
        if m := re.fullmatch(r"/blocks/([\w-]+)", path):
            for children in self.blocks.values():
                children[:] = [b for b in children if b.get("id") != m[1]]
            return httpx.Response(200, json={})
        return httpx.Response(400, json={"code": "invalid_request_url", "message": f"no route {method} {path}"})

    def _check_props(self, parent, props):
        ds = self.data_sources.get(parent.get("data_source_id"))
        if not ds:
            return
        for name, value in props.items():
            schema = ds["properties"].get(name)
            assert schema, f"unknown property {name}"
            assert list(value) == [schema["type"]], f"{name}: sent {list(value)} for {schema['type']}"
            if schema["type"] == "status" and value["status"]:
                names = [o["name"] for o in schema["status"]["options"]]
                assert value["status"]["name"] in names

    @staticmethod
    def _stored(props):
        out = {}
        for name, v in props.items():
            t = next(iter(v))
            val = v[t]
            if t in ("title", "rich_text"):
                val = [{**r, "plain_text": r["text"]["content"]} for r in val]
            out[name] = {"type": t, t: val}
        return out

    @staticmethod
    def _title(o):
        if o["object"] == "data_source":
            return "".join(r["plain_text"] for r in o["title"])
        for p in o["properties"].values():
            if p["type"] == "title":
                return "".join(r.get("plain_text", r["text"]["content"]) for r in p["title"])
        return ""

    @staticmethod
    def _404():
        return httpx.Response(404, json={"code": "object_not_found", "message": "Could not find object."})
