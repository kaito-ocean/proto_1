"""Internet for the AI Assistant chat: search the web and read one page at a time.

Everything goes through the Agent's web gate (app/agent/web.py), so the chat gets the same protections: no local or
private addresses, blocked sites from Settings → Agent, size and time limits, one request at a time, and page text
marked as untrusted so it can't give the model instructions. Turning "Internet search" or "Reading webpages" off in
Settings → Agent turns these off too. Longer research still goes to the Agent (start_agent_task).
"""

from pydantic import Field

from app.ai.tools import Tool, ToolArgs, ToolContext, ToolError

PAGE_CHARS = 5000  # enough to answer from; small local models slow down a lot with more


class WebSearchArgs(ToolArgs):
    query: str = Field(min_length=2, max_length=300, description="What to search for")


class ReadPageArgs(ToolArgs):
    url: str = Field(min_length=8, max_length=2000, description="A full http(s) link, e.g. from web_search")


def _gate(ctx: ToolContext, category: str):
    from app.agent import settings as agent_settings
    from app.agent.settings import CATEGORIES
    from app.agent.web import WebGate

    s = agent_settings.get(ctx.db)
    if s.permissions.get(category) == "off":
        raise ToolError(f"“{CATEGORIES[category]}” is turned off in Settings → Agent. Tell the user.")
    return WebGate(max_pages=1, window=1, blocked=s.blocked_domains)


async def web_search(ctx: ToolContext, a: WebSearchArgs) -> dict:
    from app.agent.web import WebError

    gate = _gate(ctx, "internet")
    try:
        results, note = await gate.search_web(a.query)
    except WebError as e:
        raise ToolError(f"Web search failed: {e}")
    finally:
        await gate.aclose()
    out: dict = {"query": a.query, "results": results[:6]}
    if note:
        out["note"] = note
    if not results:
        out["note"] = (note + ". " if note else "") + "No results: try other words"
    out["hint"] = "Cite the links you use. Read a page with read_web_page only if the snippets aren't enough."
    return out


async def read_web_page(ctx: ToolContext, a: ReadPageArgs) -> dict:
    from app.agent.web import WebError, untrusted

    gate = _gate(ctx, "browser")
    try:
        page = await gate.open_page(a.url)
    except WebError as e:
        raise ToolError(f"Couldn't read the page: {e}")
    finally:
        await gate.aclose()
    text = page.text[:PAGE_CHARS]
    return {"url": page.url, "title": page.title, "kind": page.kind,
            "content": untrusted(page.url, text), "cut_short": len(page.text) > PAGE_CHARS}


WEB_TOOLS = [
    Tool("web_search", "Search the internet (current facts, news, prices, how-tos, anything not in the user's "
         "data). Returns titles, links and snippets.", WebSearchArgs, "read", web_search),
    Tool("read_web_page", "Read the text of one web page or PDF (a link from web_search or from the user).",
         ReadPageArgs, "read", read_web_page),
]
