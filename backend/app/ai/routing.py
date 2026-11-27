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
    "tasks": ({"get_tasks", "create_task", "update_task", "delete_task"},
              r"\b(task|to-?do|deadline|due|overdue|remind|finish|complet|done|priorit|задач|дедлайн)"),
    "school": ({"get_school_assignments", "create_assignment", "update_assignment", "create_course", "update_course",
                "delete_assignment", "delete_course"},
               r"\b(assignment|exam|course|class|homework|quiz|test|lecture|grade|semester|university|school|"
               r"essay|project|study|studying|учеб|экзамен|домашк)"),
    # Canvas LMS (offered only once Canvas data exists; see tools._canvas_available)
    "canvas": ({"canvas_courses", "canvas_assignments", "canvas_calendar", "canvas_syllabus", "academic_workload"},
               r"\b(canvas|assignment|homework|due|deadline|submit|overdue|exam|midterm|final|quiz|test|syllabus|"
               r"syllabi|course|class|classes|professor|instructor|teach|lecture|grade|grading|percent|late (work|"
               r"policy|submission)|attendance|absence|miss(ed)? (a )?class|textbook|semester|term|university|"
               r"school|study|studying|workload|work on|should i (do|work|focus)|how much time|dedicate|"
               r"finish|submitted|problem set|essay|paper|report|reading|chapter|lab\b|discussion|"
               r"how many days|days (do i have|left)|how long do i have|"
               r"what do i have|what('s| is) due|учеб|экзамен|домашк|дедлайн)"),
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
    "programs": ({"list_programs", "run_program"},
                 r"\b(open|launch|run|start|program|app|quit|script|запусти|открой)\b"),
}


def register_group(name: str, tools: set[str], regex: str) -> None:
    """Modules (e.g. the academic system) add their own tool groups."""
    tools = set(tools) | (GROUPS[name][0] if name in GROUPS else set())
    GROUPS[name] = (tools, regex)
    _COMPILED[name] = re.compile(regex, re.I)
    for t in tools:
        _TOOL_GROUP[t] = name


ALWAYS = {"get_daily_summary"}  # cheap, and lets the model look things up when nothing else matched
_COMPILED = {g: re.compile(rx, re.I) for g, (_, rx) in GROUPS.items()}
_TOOL_GROUP = {t: g for g, (tools, _) in GROUPS.items() for t in tools}


def groups_for_text(text: str) -> set[str]:
    found = {g for g, rx in _COMPILED.items() if rx.search(text or "")}
    if "calendar" not in found:
        found.discard("calendar_edit")  # "add a task" is not a calendar change
    return found


def select_tools(messages: list[dict], lookback_turns: int = 2) -> set[str]:
    """Tool names to offer for the newest user message, given the conversation so far."""
    groups: set[str] = set()
    user_seen = 0
    for m in reversed(messages):
        if m.get("role") == "user":
            groups |= groups_for_text(m.get("content", ""))
            user_seen += 1
            if user_seen > lookback_turns:
                break
        elif m.get("role") == "assistant":
            for c in m.get("tool_calls") or []:
                g = _TOOL_GROUP.get((c.get("function") or {}).get("name", ""))
                if g:
                    groups.add(g)
    names = set(ALWAYS)
    for g in groups:
        names |= GROUPS[g][0]
    latest = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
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
