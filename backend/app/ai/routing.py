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
    "calendar_edit": ({"create_calendar_event", "update_calendar_event", "delete_calendar_event", "create_event"},
                      r"\b(add|create|put|schedule|book|set up|plan|move|reschedul|postpone|shift|cancel|delete|"
                      r"remove|change|rename|extend|shorten|invite|repeat|every|добав|перенес|отмен|удал)"),
    "tasks": ({"get_tasks", "create_task", "update_task", "delete_task"},
              r"\b(task|to-?do|deadline|due|overdue|remind|finish|complet|done|priorit|задач|дедлайн)"),
    "school": ({"get_school_assignments", "create_assignment", "update_assignment"},
               r"\b(assignment|exam|course|class|homework|quiz|test|lecture|grade|semester|university|school|"
               r"essay|project|study|studying|учеб|экзамен|домашк)"),
    "notes": ({"search_notes", "get_note", "create_note"},
              r"\b(note|notes|flashcard|summar|study guide|practice question|explain my|write down|"
              r"заметк)"),
    "habits": ({"get_habit_progress", "log_habit"},
               r"\b(habit|streak|went to|i did|i ran|ran \d|workout|worked out|gym|read \d|meditat|sleep|"
               r"walked|exercise|привычк)"),
    "memory": ({"save_memory"}, r"\b(remember|don'?t forget|my name|i prefer|i like|i usually|i always|запомни)"),
    "notion": ({"search_notion", "get_notion_page", "create_notion_page", "update_notion_page"}, r"\bnotion\b"),
    "groups": ({"list_telegram_groups", "get_group_messages"},
               r"\b(group|chat|telegram|members|what did (they|people|everyone)|summar|групп|чат)"),
    "programs": ({"list_programs", "run_program"},
                 r"\b(open|launch|run|start|program|app|quit|script|запусти|открой)\b"),
}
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
    return names


def rule_topics(tool_names: set[str]) -> set[str]:
    """Which topic rules to include (the always-offered tool doesn't pull in its group's rules)."""
    topics = {_TOOL_GROUP[t] for t in tool_names - ALWAYS if t in _TOOL_GROUP}
    if "calendar_edit" in topics:
        topics.add("calendar")
    return topics
