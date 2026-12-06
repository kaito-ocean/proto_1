"""Pick which tools to show the model for a message.

The local model reads every tool description on every round, and that reading is most of the wait. So each
message gets only the tool groups its words point to, plus the groups used in the last few turns (follow-ups
like "yes" or "the second one"). This only affects what the model is shown: permissions are still checked
before every tool runs, and a known tool the model calls anyway still works (it's checked the same way).
"""

import re

GROUPS: dict[str, tuple[set[str], str]] = {
    # group: (tool names, keyword regex)
    "overview": ({"get_daily_summary", "get_weekly_report", "plan_week"},
                 r"\b(today|my day|plan|week|weekly|report|progress|overview|summary of (my|the) day|"
                 r"what should i do|what('s| is) next|how am i doing|сегодня|недел|план)"),
    "calendar": ({"get_calendar_events", "find_available_slots", "get_free_time", "analyze_schedule", "get_schedule"},
                 r"\b(calendar|schedul|event|meeting|appointment|free|busy|availab|book|reschedul|move|postpone|"
                 r"cancel|tomorrow|tonight|today|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
                 r"weekend|next week|this week|morning|afternoon|evening|dentist|doctor|lunch|dinner|"
                 r"when|time|at \d|\d ?(am|pm)|\d:\d\d|hour|расписан|календар|встреч|свобод|занят|завтра|когда)"),
    # Changing the calendar: the biggest schemas, so only when the words ask for a change.
    "calendar_edit": ({"create_calendar_event", "update_calendar_event", "delete_calendar_event", "create_event",
                       "update_event", "delete_event"},
                      r"\b(add|create|put|schedule|book|set up|plan|move|reschedul|postpone|shift|cancel|delete|"
                      r"remove|change|rename|extend|shorten|invite|repeat|every|добав|перенес|отмен|удал)"),
    "tasks": ({"get_tasks", "create_task", "update_task", "delete_task", "add_subtasks"},
              r"\b(task|to-?do|deadline|due|overdue|remind|finish|complet|done|priorit|subtask|checklist|step|"
              r"inbox|project|задач|дедлайн)"),
    "school": ({"get_school_assignments", "create_assignment", "update_assignment", "create_course", "update_course",
                "delete_assignment", "delete_course"},
               r"\b(assignment|exam|course|class|homework|quiz|test|lecture|grade|semester|university|school|"
               r"essay|project|study|studying|учеб|экзамен|домашк)"),
    # Canvas LMS (offered only once Canvas data exists; see tools._canvas_available)
    "canvas": ({"canvas_courses", "canvas_assignments", "canvas_calendar", "canvas_syllabus", "academic_workload"},
               r"\b(canvas|assignments?|homework|\bdue\b|deadlines?|submit|overdue|exams?|midterm|final|quiz|"
               r"test\b|syllab|courses?|professor|instructor|teach|late (work|policy|submission)|attendance|absence|"
               r"miss(ed)? (a )?class|textbook|finish|submitted|problem set|how many days|days (do i have|left)|"
               r"how long do i have|what do i have|what('s| is) due|work on|should i (do|work|focus)|dedicate|"
               r"workload|учеб|экзамен|домашк|дедлайн)"),
    "notes": ({"search_notes", "get_note", "create_note", "update_note", "delete_note"},
              r"\b(note|notes|summar|study guide|explain my|write down|"
              r"заметк)"),
    "habits": ({"get_habit_progress", "log_habit", "create_habit", "update_habit", "delete_habit", "unlog_habit"},
               r"\b(hab+it|habbits?|routine|streak|went to|i did|i ran|ran \d|workout|worked out|gym|read \d|meditat|sleep|"
               r"walked|exercise|привычк)"),
    "goals": ({"get_goals", "create_goal", "update_goal", "delete_goal"},
              r"\b(goal|target|objective|milestone|aim|resolution|progress on|цел)"),
    "memory": ({"save_memory"}, r"\b(remember|don'?t forget|my name|i prefer|i like|i usually|i always|запомни)"),
    "notion": ({"search_notion", "get_notion_page", "create_notion_page", "update_notion_page"}, r"\bnotion\b"),
    "groups": ({"list_telegram_groups", "get_group_messages"},
               r"\b(group|chat|telegram|members|what did (they|people|everyone)|summar|групп|чат)"),
    "videos": ({"save_video"}, r"\b(video|youtube|youtu\.?be|watch ?later|watch ?list|clip)\b"),
    "web": ({"web_search", "read_web_page"},
            r"\b(search|google|look (it )?up|internet|web\b|online|website|https?://|www\.|\.com\b|news|latest|"
            r"current(ly)?|right now|price|cost|weather|forecast|score|who (is|was|won)|wikipedia|link|source|"
            r"найди|поищи|интернет|новост)"),
    "agent": ({"start_agent_task"},
              r"\b(research|investigat|explore|look into|find out (about|everything)|deep dive|in the background|"
              r"agent|browse|search the (web|internet)|online|website|articles?|papers?|youtube|my files|folder)"),
    "programs": ({"list_programs", "run_program"},
                 r"\b(open|launch|run|start|program|app|quit|script|запусти|открой)\b"),
}


MAX_TOOLS = 22  # reading tool descriptions is most of the model's work: never offer more than this at once
_WRITE_GATES: dict[str, tuple[set[str], re.Pattern | None]] = {}
_AFFIRM = re.compile(r"^\s*(yes|yeah|yep|sure|ok|okay|please|go ahead|do it|sounds good|confirm|save|add (it|them|all))",
                     re.I)


def register_group(name: str, tools: set[str], regex: str, writes: set[str] | None = None,
                   intent: str | None = None) -> None:
    """Modules (e.g. the academic system) add their own tool groups. `writes` are offered only when the message
    asks for a change (edit words, the group's `intent` words, or a yes to a proposal)."""
    tools = set(tools) | (GROUPS[name][0] if name in GROUPS else set())
    GROUPS[name] = (tools, regex)
    _COMPILED[name] = re.compile(regex, re.I)
    for t in tools:
        _TOOL_GROUP[t] = name
    if writes:
        _WRITE_GATES[name] = (set(writes), re.compile(intent, re.I) if intent else None)


def group_scores(text: str) -> dict[str, int]:
    """How strongly a message points at each group (number of keyword matches)."""
    out = {g: len(rx.findall(text or "")) for g, rx in _COMPILED.items()}
    out = {g: n for g, n in out.items() if n}
    if "calendar" not in out:
        out.pop("calendar_edit", None)
    return out


ALWAYS = {"get_daily_summary"}  # cheap, and lets the model look things up when nothing else matched
_COMPILED = {g: re.compile(rx, re.I) for g, (_, rx) in GROUPS.items()}
_TOOL_GROUP = {t: g for g, (tools, _) in GROUPS.items() for t in tools}


def groups_for_text(text: str) -> set[str]:
    found = {g for g, rx in _COMPILED.items() if rx.search(text or "")}
    if "calendar" not in found:
        found.discard("calendar_edit")  # "add a task" is not a calendar change
    return found


def select_tools(messages: list[dict], lookback_turns: int = 2) -> set[str]:
    """Tool names to offer for the newest user message, given the conversation so far.

    Groups the newest message points at come first (by number of keyword matches); groups from the previous turns
    and tools the assistant just used follow, so follow-ups ("yes", "the second one") still work. Groups are added
    in that order until MAX_TOOLS is reached."""
    latest = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
    score: dict[str, float] = {g: 10.0 + n for g, n in group_scores(latest).items()}
    user_seen = 0
    for m in reversed(messages):
        if m.get("role") == "user":
            user_seen += 1
            if user_seen == 1:
                continue
            if user_seen > lookback_turns + 1:
                break
            for g, n in group_scores(m.get("content", "")).items():
                score[g] = max(score.get(g, 0), 1.0 + n / 10)
        elif m.get("role") == "assistant" and user_seen <= lookback_turns:
            for c in m.get("tool_calls") or []:
                g = _TOOL_GROUP.get((c.get("function") or {}).get("name", ""))
                if g:
                    score[g] = max(score.get(g, 0), 5.0)
    wants_change = bool(_EDIT.search(latest) or _AFFIRM.search(latest))
    names = set(ALWAYS)
    for g in sorted(score, key=lambda g: (-score[g], len(GROUPS[g][0]))):  # ties: the more specific (smaller) group
        tools = set(GROUPS[g][0])
        gate = _WRITE_GATES.get(g)
        if gate and not (wants_change or (gate[1] and gate[1].search(latest))):
            tools -= gate[0]
        if names and len(names | tools) > MAX_TOOLS and len(names) > len(ALWAYS):
            continue  # this group doesn't fit any more; smaller later groups still might
        names |= tools
    if "make_flashcards" in names and re.search(r"flashcard|\bcards?\b|\bquiz", latest, re.I):
        names -= {"search_notes", "get_note"}  # flashcards/quizzes come from all materials (notes included)
    if {"canvas_assignments", "get_school_assignments"} <= names and not _EDIT.search(latest) and _canvas_ready():
        # canvas_assignments already lists Canvas work AND the user's own School items: offering both makes the
        # model count the same assignment twice. Editing still gets both (School ids come from either).
        names.discard("get_school_assignments")
    return names


_EDIT = re.compile(r"\b(add|create|change|update|edit|rename|mark|done|finished|complete|delete|remove|move|"
                   r"priorit|archive|class time|reschedul|set|put)", re.I)


def _canvas_ready() -> bool:
    from app.ai.tools import _canvas_available  # lazy: tools imports routing's users, not the other way round
    return _canvas_available()


def rule_topics(tool_names: set[str]) -> set[str]:
    """Which topic rules to include (the always-offered tool doesn't pull in its group's rules)."""
    topics = {_TOOL_GROUP[t] for t in tool_names - ALWAYS if t in _TOOL_GROUP}
    if "calendar_edit" in topics:
        topics.add("calendar")
    return topics
