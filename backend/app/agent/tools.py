"""The agent's tools. Each one has a FIXED permission category and operation; the runner asks
permissions.decide() before every call, so the model can't get around a setting by picking another tool.

Tool sets keep the list short for small local models: a task is offered only the sets its objective needs
(research, files, personal, execution, apps), plus the always-on core (notes, memory, plan, finish).
The app's existing assistant tools (tasks, calendar, habits, school, Notion, Canvas…) are wrapped too, with
their reads under personal data and their writes under the matching category.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.agent import daily, execution, files, journal, memory
from app.agent.settings import AgentSettings
from app.agent.web import WebError, WebGate, untrusted
from app.db.models import AgentNote, AgentTask, Discovery, utcnow


class AgentToolError(Exception):
    """Returned to the model as the tool's error (and journaled as a failure)."""


@dataclass
class Ctx:
    db: Session
    task: AgentTask
    settings: AgentSettings
    gate: WebGate
    app_state: Any
    tz: Any
    finished: dict | None = None      # set by finish()
    sources: list[dict] = field(default_factory=list)  # sources touched by this call (for the journal)


class Args(BaseModel):
    model_config = ConfigDict(extra="ignore")


@dataclass
class AgentTool:
    name: str
    description: str
    args: type[Args]
    category: str | None            # permission category; None = the agent's own records (always allowed)
    op: str                          # read | write | delete | execute | send
    run: Callable[[Ctx, Any], Awaitable[dict]]
    journal: str                     # journal category
    toolset: str = "core"
    counts_page: bool = False
    describe: Callable[[Any], str] | None = None  # human sentence for approvals / journal
    schema_from: type[BaseModel] | None = None      # wrapped app tools: show the original argument schema

    def schema(self) -> dict:
        from app.ai.tools import _compact_schema
        s = _compact_schema(self.schema_from or self.args)
        s.setdefault("properties", {})["purpose"] = {"type": "string", "description": "Why you're doing this (one short sentence)"}
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": s}}

    def sentence(self, a: Any) -> str:
        if self.describe:
            try:
                return self.describe(a)
            except Exception:
                pass
        brief = json.dumps(a.model_dump(exclude_none=True), ensure_ascii=False)[:200]
        return f"{self.name} {brief}"


# ================================================================ research

class QueryArgs(Args):
    query: str = Field(min_length=2, max_length=300)


async def web_search(ctx: Ctx, a: QueryArgs) -> dict:
    try:
        res, note = await ctx.gate.search_web(a.query)
    except WebError as e:
        raise AgentToolError(str(e))
    if not res:
        note = (note + ". " if note else "") + "No results; try different words or search_papers"
    return {"results": res, **({"note": note} if note else {})}


class UrlArgs(Args):
    url: str = Field(min_length=8, max_length=2000)


async def open_page(ctx: Ctx, a: UrlArgs) -> dict:
    try:
        page = await ctx.gate.open_page(a.url)
    except WebError as e:
        raise AgentToolError(str(e))
    journal.add_source(ctx.db, ctx.task, page.url, page.title, page.kind, page.text[:400])
    ctx.sources.append({"title": page.title, "url": page.url})
    return {"url": page.url, "title": page.title, "kind": page.kind,
            "pages_read": f"{ctx.gate.pages_read}/{ctx.gate.max_pages}",
            "content": untrusted(page.url, page.text[:6000]),
            "links": page.links[:12]}


async def search_papers(ctx: Ctx, a: QueryArgs) -> dict:
    try:
        return {"papers": await ctx.gate.search_papers(a.query)}
    except WebError as e:
        raise AgentToolError(str(e))


async def search_videos(ctx: Ctx, a: QueryArgs) -> dict:
    try:
        return {"videos": await ctx.gate.search_videos(a.query)}
    except WebError as e:
        raise AgentToolError(str(e))


# ================================================================ files

class PathArgs(Args):
    path: str = Field(default="", max_length=1000)


class SearchFilesArgs(Args):
    query: str = Field(min_length=1, max_length=200)
    folder: str | None = None


class WriteArgs(Args):
    path: str = Field(min_length=1, max_length=1000)
    content: str = Field(max_length=200_000)
    mode: Literal["create", "overwrite", "append"] = "create"


class MoveArgs(Args):
    source: str = Field(min_length=1, max_length=1000)
    destination: str = Field(min_length=1, max_length=1000)


def _files(fn):
    async def run(ctx: Ctx, a):
        try:
            out = fn(ctx, a)
        except files.FileError as e:
            raise AgentToolError(str(e))
        except OSError as e:
            raise AgentToolError(f"File system error: {e.strerror or e}")
        for k in ("path", "folder", "moved", "moved_to_trash"):
            if k in out:
                ctx.sources.append({"title": out[k], "path": out[k]})
                break
        if "text" in out:
            out["text"] = untrusted(out["path"], out["text"])
        return out
    return run


# ================================================================ execution

class CommandArgs(Args):
    command: str = Field(min_length=1, max_length=40)
    args: list[str] = Field(default_factory=list)


class ProgramArgs(Args):
    name: str = Field(min_length=1, max_length=40)


class AppArgs(Args):
    action: Literal["open", "type", "key", "menu"]
    app: str = Field(min_length=1, max_length=60)
    text: str | None = None
    key: str | None = None
    modifiers: list[str] | None = None
    menu: list[str] | None = None


async def run_command(ctx: Ctx, a: CommandArgs) -> dict:
    try:
        return await execution.run_command(ctx.settings, a.command, a.args)
    except (execution.ExecError, files.FileError) as e:
        raise AgentToolError(str(e))


async def list_programs(ctx: Ctx, a: Args) -> dict:
    return {"programs": _programs(ctx.db) or "None yet. The user can add some in Settings → Programs."}


def _programs(db) -> list[dict]:
    from sqlalchemy import select
    from app.db.models import ApprovedProgram
    return [{"name": p.name, "description": p.description} for p in db.scalars(select(ApprovedProgram))]


async def run_program(ctx: Ctx, a: ProgramArgs) -> dict:
    from app.services import programs
    from app.services.common import Invalid, NotFound
    try:
        prog = programs.find(ctx.db, a.name)
        return await programs.run(ctx.db, prog)
    except (Invalid, NotFound) as e:
        raise AgentToolError(str(e))


async def control_app(ctx: Ctx, a: AppArgs) -> dict:
    try:
        return await execution.app_action(ctx.settings, a.action, a.app, a.text, a.key, a.modifiers, a.menu)
    except execution.ExecError as e:
        raise AgentToolError(str(e))


# ================================================================ notes, memory, plan, discoveries

class NoteSearchArgs(Args):
    query: str = Field(default="", max_length=200)


async def note_search(ctx: Ctx, a: NoteSearchArgs) -> dict:
    notes = journal.search_notes(ctx.db, a.query, limit=10)
    return {"notes": [{"id": n.id, "title": n.title, "topic": n.topic, "summary": (n.summary or "")[:200],
                       "updated": n.updated_at.date().isoformat()} for n in notes]}


class NoteIdArgs(Args):
    note_id: int


def _note(ctx: Ctx, nid: int) -> AgentNote:
    n = ctx.db.get(AgentNote, nid)
    if n is None:
        raise AgentToolError(f"No research note {nid}; use note_search to find ids")
    return n


async def note_read(ctx: Ctx, a: NoteIdArgs) -> dict:
    n = _note(ctx, a.note_id)
    return {"id": n.id, "title": n.title, "topic": n.topic, "objective": n.objective, "summary": n.summary,
            "findings": (n.findings or "")[-5000:], "conclusions": n.conclusions, "sources": n.sources,
            "related_topics": n.related_topics, "follow_ups": n.follow_ups}


class Source(BaseModel):
    title: str = Field(default="", max_length=300)
    url: str = Field(default="", max_length=2000)


class NoteCreateArgs(Args):
    title: str = Field(min_length=3, max_length=200)
    topic: str | None = Field(default=None, max_length=100)
    category: str | None = Field(default=None, max_length=50)
    objective: str | None = None
    summary: str | None = None
    findings: str | None = None
    conclusions: str | None = None
    sources: list[Source] = Field(default_factory=list)
    related_topics: list[str] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)


def _real_sources(ctx: Ctx, items: list[Source]) -> list[dict]:
    """Only sources the agent actually opened in this task are accepted as citations (no invented links)."""
    from sqlalchemy import select
    from app.db.models import AgentSource
    read = {s.url for s in ctx.db.scalars(select(AgentSource).where(AgentSource.task_id == ctx.task.id))}
    out = []
    for s in items:
        if s.url and s.url in read:
            out.append({"title": s.title or s.url, "url": s.url})
        elif s.url:
            out.append({"title": s.title or s.url, "url": s.url, "unverified": True})
    return out


async def note_create(ctx: Ctx, a: NoteCreateArgs) -> dict:
    n = journal.create_note(ctx.db, task_id=ctx.task.id, project=ctx.task.project, title=a.title, topic=a.topic,
                            category=a.category, objective=a.objective, summary=a.summary, findings=a.findings,
                            conclusions=a.conclusions, sources=_real_sources(ctx, a.sources),
                            related_topics=a.related_topics, follow_ups=a.follow_ups)
    return {"note_id": n.id, "saved": True}


class NoteAppendArgs(Args):
    note_id: int
    findings: str | None = None
    summary: str | None = None
    conclusions: str | None = None
    sources: list[Source] = Field(default_factory=list)
    related_topics: list[str] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)


async def note_append(ctx: Ctx, a: NoteAppendArgs) -> dict:
    n = journal.append_note(ctx.db, _note(ctx, a.note_id), findings=a.findings, summary=a.summary,
                            conclusions=a.conclusions, sources=_real_sources(ctx, a.sources),
                            related_topics=a.related_topics, follow_ups=a.follow_ups)
    return {"note_id": n.id, "appended": True, "previous_version_kept": True}


class NoteLinkArgs(Args):
    note_id: int
    other_note_id: int


async def note_link(ctx: Ctx, a: NoteLinkArgs) -> dict:
    journal.link_notes(ctx.db, _note(ctx, a.note_id), _note(ctx, a.other_note_id))
    return {"linked": [a.note_id, a.other_note_id]}


class RememberArgs(Args):
    content: str = Field(min_length=5, max_length=500)
    category: Literal["preference", "objective", "project", "research", "knowledge", "decision", "observation"] = "knowledge"
    importance: int = Field(default=3, ge=1, le=5)


async def remember(ctx: Ctx, a: RememberArgs) -> dict:
    m, what = memory.remember(ctx.db, a.content, a.category, a.importance, source=f"agent task {ctx.task.id}")
    return {"memory_id": m.id, "result": what}


async def recall(ctx: Ctx, a: QueryArgs) -> dict:
    return {"memories": [{"id": m.id, "category": m.category, "content": m.content}
                         for m in memory.recall(ctx.db, a.query, k=8)]}


class PlanArgs(Args):
    steps: list[str] = Field(min_length=1, max_length=10)
    done: list[int] = Field(default_factory=list, description="Numbers (1-based) of steps already finished")


async def update_plan(ctx: Ctx, a: PlanArgs) -> dict:
    ctx.task.plan = [{"step": s[:200], "done": (i + 1) in a.done} for i, s in enumerate(a.steps)]
    ctx.db.commit()
    return {"plan": ctx.task.plan}


class DiscoveryArgs(Args):
    topic: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=20, max_length=3000)
    why: str = Field(min_length=10, max_length=1000, description="Why this matters to the user")
    related_topics: list[str] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    score: int = Field(ge=1, le=10, description="Honest quality/relevance score; 7+ means worth showing the user")
    interest: str | None = None


async def save_discovery(ctx: Ctx, a: DiscoveryArgs) -> dict:
    from sqlalchemy import select
    srcs = [s for s in _real_sources(ctx, a.sources) if not s.get("unverified")]
    if not srcs:
        raise AgentToolError("A discovery needs at least one source you actually opened in this task")
    for d in ctx.db.scalars(select(Discovery).order_by(Discovery.id.desc()).limit(200)):
        if memory.similarity(a.topic, d.topic) >= 0.6:
            raise AgentToolError(f"Already discovered: “{d.topic}” ({d.created_at.date()}). Pick a different angle.")
    if a.score < ctx.settings.discovery.threshold:
        return {"saved": False, "reason": f"Score {a.score} is below the threshold "
                                          f"{ctx.settings.discovery.threshold}; not shown to the user"}
    d = Discovery(topic=a.topic, description=a.description, why=a.why, related_topics=a.related_topics or None,
                  sources=srcs, score=a.score, interest=a.interest, task_id=ctx.task.id)
    ctx.db.add(d)
    ctx.db.commit()
    return {"saved": True, "discovery_id": d.id}


class FinishArgs(Args):
    summary: str = Field(min_length=3, max_length=8000,
                         description="The actual answer or result with the concrete facts (exact numbers, names, dates) "
                                     "taken from tool results — not just 'I found it'")
    findings: str | None = Field(default=None, max_length=20000)
    conclusions: str | None = Field(default=None, max_length=4000,
                                    description="Conclusions; label assumptions as assumptions")
    next_steps: list[str] = Field(default_factory=list)
    success: bool = Field(default=True, description="False if the objective could not be achieved")


async def finish(ctx: Ctx, a: FinishArgs) -> dict:
    ctx.finished = a.model_dump()
    return {"finished": True}


class MessageArgs(Args):
    text: str = Field(min_length=2, max_length=2000)


async def message_me(ctx: Ctx, a: MessageArgs) -> dict:
    from app.agent import notify
    notify.send(ctx.db, "agent_message", f"agent-msg:{ctx.task.id}:{utcnow().timestamp():.0f}",
                f"From the agent: {ctx.task.title}", a.text, priority="normal")
    return {"sent": True}


class DaysArgs(Args):
    days: int = Field(default=7, ge=1, le=21)


async def analyze_my_life(ctx: Ctx, a: DaysArgs) -> dict:
    return daily.analyze(ctx.db, a.days)


# ================================================================ registry

def _d(fmt: str):
    return lambda a: fmt.format(**a.model_dump())


TOOLS: dict[str, AgentTool] = {t.name: t for t in [
    AgentTool("web_search", "Search the web (DuckDuckGo). Returns titles, links and snippets.", QueryArgs,
              "internet", "read", web_search, "research", "research", describe=_d("Searched the web for “{query}”")),
    AgentTool("open_page", "Read one webpage or online PDF (one at a time; counts toward the page limit).", UrlArgs,
              "browser", "read", open_page, "research", "research", counts_page=True, describe=_d("Read {url}")),
    AgentTool("search_papers", "Search academic papers (OpenAlex, Semantic Scholar, arXiv).", QueryArgs, "internet",
              "read", search_papers, "research", "research", describe=_d("Searched papers for “{query}”")),
    AgentTool("search_videos", "Search YouTube videos.", QueryArgs, "internet", "read", search_videos, "research",
              "research", describe=_d("Searched YouTube for “{query}”")),
    AgentTool("list_folder", "List a folder the agent may access (default: its workspace).", PathArgs, "file_read",
              "read", _files(lambda c, a: files.list_folder(c.settings, a.path)), "files", "files",
              describe=_d("Listed folder {path}")),
    AgentTool("read_file", "Read a text file, PDF or document in an allowed folder.", PathArgs, "file_read", "read",
              _files(lambda c, a: files.read_file(c.settings, a.path)), "files", "files", describe=_d("Read file {path}")),
    AgentTool("search_files", "Find files by name or text in allowed folders.", SearchFilesArgs, "file_read", "read",
              _files(lambda c, a: files.search_files(c.settings, a.query, a.folder)), "files", "files",
              describe=_d("Searched files for “{query}”")),
    AgentTool("write_file", "Create, overwrite or append to a file (relative paths go in the agent workspace). "
              "The previous version is kept.", WriteArgs, "file_write", "write",
              _files(lambda c, a: files.write_file(c.settings, a.path, a.content, a.mode)), "files", "files",
              describe=lambda a: f"{a.mode.capitalize()} file {a.path} ({len(a.content)} characters)"),
    AgentTool("make_folder", "Create a folder in a read/write folder.", PathArgs, "file_write", "write",
              _files(lambda c, a: files.make_folder(c.settings, a.path)), "files", "files",
              describe=_d("Create folder {path}")),
    AgentTool("move_file", "Move or rename a file or folder (never overwrites).", MoveArgs, "file_write", "write",
              _files(lambda c, a: files.move(c.settings, a.source, a.destination)), "files", "files",
              describe=_d("Move {source} → {destination}")),
    AgentTool("trash_file", "Move a file or folder to the Trash (recoverable).", PathArgs, "deletion", "delete",
              _files(lambda c, a: files.trash(c.settings, a.path)), "files", "files",
              describe=_d("Move {path} to the Trash")),
    AgentTool("list_programs", "List approved scripts and programs the agent may run.", Args, "scripts", "read",
              list_programs, "automation", "execution", describe=lambda a: "Listed approved programs"),
    AgentTool("run_program", "Run an approved script or program by name.", ProgramArgs, "scripts", "execute",
              run_program, "automation", "execution", describe=_d("Run approved program “{name}”")),
    AgentTool("run_command", "Run an allow-listed command (no shell; plain arguments).", CommandArgs, "terminal",
              "execute", run_command, "automation", "execution",
              describe=lambda a: f"Run command: {' '.join([a.command, *a.args])}"),
    AgentTool("control_app", "Control a Mac app: open it, type text, press a key, or click a menu item.", AppArgs,
              "apps", "execute", control_app, "automation", "apps",
              describe=lambda a: f"{a.app}: {a.action} " + (a.text or a.key or " › ".join(a.menu or []) or "")),
    AgentTool("analyze_my_life", "Analyze the user's next days: conflicts, overloaded days, free time, deadlines, "
              "neglected habits, goal progress, suggestions.", DaysArgs, "personal_data", "read", analyze_my_life,
              "analysis", "personal", describe=_d("Analyzed the next {days} days")),
    AgentTool("note_search", "Search your research notes (do this before starting new research).", NoteSearchArgs,
              None, "read", note_search, "notes", describe=_d("Searched research notes for “{query}”")),
    AgentTool("note_read", "Read one research note.", NoteIdArgs, None, "read", note_read, "notes",
              describe=_d("Read research note {note_id}")),
    AgentTool("note_create", "Save a new research note (summary, findings, sources you opened, conclusions).",
              NoteCreateArgs, None, "write", note_create, "notes", describe=_d("Created research note “{title}”")),
    AgentTool("note_append", "Add findings/sources/conclusions to an existing note (history is kept).",
              NoteAppendArgs, None, "write", note_append, "notes", describe=_d("Added findings to note {note_id}")),
    AgentTool("note_link", "Link two related research notes.", NoteLinkArgs, None, "write", note_link, "notes",
              describe=_d("Linked notes {note_id} and {other_note_id}")),
    AgentTool("remember", "Save a lasting fact, decision or preference to long-term memory (only important things).",
              RememberArgs, None, "write", remember, "memory", describe=_d("Remembered: {content}")),
    AgentTool("recall", "Look up long-term memory.", QueryArgs, None, "read", recall, "memory",
              describe=_d("Recalled memories about “{query}”")),
    AgentTool("update_plan", "Write or revise your plan (2-6 steps) and mark finished steps.", PlanArgs, None, "write",
              update_plan, "planning", describe=lambda a: f"Updated plan ({len(a.steps)} steps, {len(a.done)} done)"),
    AgentTool("save_discovery", "Save an interesting discovery for the user (needs a real source and an honest score).",
              DiscoveryArgs, None, "write", save_discovery, "discovery", "discovery",
              describe=_d("Proposed discovery “{topic}” (score {score})")),
    AgentTool("message_me", "Send the user a short message (Telegram / notification).", MessageArgs, "messaging",
              "send", message_me, "messaging", "personal", describe=lambda a: f"Message to you: {a.text[:120]}"),
    AgentTool("finish", "Finish the task with a summary of what was really found or done.", FinishArgs, None, "write",
              finish, "planning", describe=lambda a: "Finished the task"),
]}


# ---------------------------------------------------------------- the app's existing tools, wrapped

APP_READS = {"get_daily_summary", "get_tasks", "get_schedule", "get_calendar_events", "find_available_slots",
             "get_free_time", "analyze_schedule", "get_school_assignments", "get_habit_progress", "get_goals",
             "search_notes", "get_note", "get_weekly_report", "search_notion", "get_notion_page", "canvas_courses",
             "canvas_assignments", "canvas_calendar", "academic_workload", "list_telegram_groups", "get_group_messages"}
APP_WRITES = {"create_task", "update_task", "create_event", "create_calendar_event", "update_calendar_event",
              "log_habit", "create_note", "create_goal", "update_goal", "create_notion_page", "update_notion_page",
              "delete_task", "delete_calendar_event", "add_subtasks"}


def _app_category(name: str, write: bool) -> str:
    if "notion" in name:
        return "notion"
    if name.startswith("canvas") or name == "academic_workload":
        return "canvas"
    if "group" in name:
        return "telegram"
    if write and ("calendar" in name or name.endswith("_event")):
        return "calendar"
    return "personal_data"


def _wrap_app_tool(t) -> AgentTool:
    from app.ai import tools as app_tools

    async def run(ctx: Ctx, a: Any) -> dict:
        tctx = app_tools.ToolContext(db=ctx.db, tz=ctx.tz, notion=getattr(ctx.app_state.notion, "client", None),
                                     gcal=ctx.app_state.gcal, gsync=ctx.app_state.gsync)
        try:
            args = app_tools.parse_args(t, a.model_dump(exclude_none=True), ctx.tz)
            return await app_tools.execute(t, tctx, args)
        except (app_tools.ToolError, ValidationError, ValueError) as e:
            raise AgentToolError(str(e)[:500])

    write = t.kind == "write"
    op = "delete" if t.destructive else ("write" if write else "read")
    return AgentTool(t.name, t.description.replace("Propose ", "").replace(" (user confirms)", ""), Passthrough,
                     _app_category(t.name, write), op, run,
                     "calendar" if "calendar" in t.name or "event" in t.name else "personal", "personal",
                     describe=(lambda a, t=t: _app_sentence(t, a)), schema_from=t.args)


class Passthrough(Args):
    """Wrapped app tools: their own argument model validates (in run); this keeps every field."""
    model_config = ConfigDict(extra="allow")


def _app_sentence(t, a) -> str:
    try:
        from app.ai import tools as app_tools
        from app.db.session import SessionLocal
        with SessionLocal() as db:
            from app.services.common import user_tz
            tz = user_tz(db)
            args = app_tools.parse_args(t, a.model_dump(exclude_none=True), tz)
            if t.describe:
                return t.describe(app_tools.ToolContext(db=db, tz=tz), args)
    except Exception:
        pass
    return f"{t.name} {json.dumps(a.model_dump(exclude_none=True), ensure_ascii=False)[:200]}"


def register_app_tools() -> None:
    from app.ai.tools import TOOLS as APP
    for name in APP_READS | APP_WRITES:
        if name in APP and name not in TOOLS:
            TOOLS[name] = _wrap_app_tool(APP[name])


# ---------------------------------------------------------------- choosing tools for a task

TOOLSET_WORDS = {
    "research": r"research|explore|investigat|look into|find out|learn|compare|sources?|papers?|articles?|web|internet|"
                r"news|latest|current|developments|video|youtube|study of|what is|who is|how does|report|discover",
    "files": r"files?|folders?|documents?|pdf|organi[sz]e|rename|move|desktop|downloads|workspace|save (it|this|a) (as|to)|"
             r"write (a|the) (doc|report|summary|file)|\.md|\.txt|notes? (file|folder)",
    "personal": r"calendar|schedule|tasks?|habits?|goals?|deadline|exam|assignment|homework|my (day|week)|tomorrow|"
                r"today|free time|conflict|overload|plan my|canvas|notion|class|course|remind",
    "execution": r"\b(run|execute|script|program|command|automate)\b",
    "apps": r"\b(open|click|type|press|menu|app|application|control)\b",
}


def toolsets_for(objective: str, kind: str) -> set[str]:
    text = objective.lower()
    sets = {k for k, rx in TOOLSET_WORDS.items() if re.search(rx, text)}
    if kind in ("research", "discovery"):
        sets.add("research")
    if kind == "discovery":
        sets.add("discovery")
    if kind == "analysis":
        sets.add("personal")
    if not sets:
        sets = {"research", "personal"}
    return sets


def offered(objective: str, kind: str, settings: AgentSettings) -> list[AgentTool]:
    """Tools shown to the model: the needed sets, minus anything the settings block outright."""
    from app.agent.permissions import decide
    sets = toolsets_for(objective, kind) | {"core"}
    out = []
    for t in TOOLS.values():
        if t.toolset not in sets:
            continue
        if t.toolset == "discovery" and kind != "discovery":
            continue
        if t.category and decide(settings, t.category, t.op).decision == "deny":
            continue  # don't tempt the model with tools it can't use (they'd be refused anyway)
        if t.name == "search_videos":
            from app.agent.web import youtube_configured
            if not youtube_configured():
                continue
        out.append(t)
    return out[:28]
