"""THE permission decision for every agent action. Based only on the user's settings and the tool's fixed
classification — never on anything the model, a webpage or a file says.

Result: allow (run now) · ask (pause the task, approval queue) · deny (the tool returns an error to the model).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.agent.settings import CATEGORIES, AgentSettings

Decision = Literal["allow", "ask", "deny"]
Op = Literal["read", "write", "delete", "execute", "send"]

# What each mode allows before per-category overrides.
_MODE: dict[str, dict[str, Decision]] = {
    #               read     write    delete  execute  send
    "restricted": {"read": "deny", "write": "deny", "delete": "deny", "execute": "deny", "send": "deny"},
    "observer":   {"read": "allow", "write": "deny", "delete": "deny", "execute": "deny", "send": "deny"},
    "assistant":  {"read": "allow", "write": "ask", "delete": "ask", "execute": "ask", "send": "ask"},
    "autonomous": {"read": "allow", "write": "allow", "delete": "ask", "execute": "ask", "send": "allow"},
}
# Restricted mode still lets the agent look at the app's own data and its own notes (nothing outside the app).
_RESTRICTED_READS = {"personal_data", "calendar"}

# Hard floors: these always need approval at least, whatever the settings say (only "off" is stricter).
ALWAYS_ASK = {"deletion", "terminal", "apps", "system"}


@dataclass
class Verdict:
    decision: Decision
    reason: str


def decide(s: AgentSettings, category: str, op: Op) -> Verdict:
    if category not in CATEGORIES:
        return Verdict("deny", f"Unknown permission category {category}")
    if not s.enabled:
        return Verdict("deny", "The agent is switched off in Settings → Agent")
    if category == "apps" and not s.app_control:
        return Verdict("deny", "App control is off (Settings → Agent → Controlling other apps)")
    base = _MODE[s.mode][op]
    if s.mode == "restricted" and op == "read" and category in _RESTRICTED_READS:
        base = "allow"
    level = s.permissions.get(category, "default")
    if level == "off":
        return Verdict("deny", f"“{CATEGORIES[category]}” is turned off in Settings → Agent")
    decision: Decision = base if level == "default" else ("ask" if level == "ask" else "allow")
    if s.mode == "observer" and op != "read" and level == "default":
        return Verdict("deny", "Observer mode: the agent can look and suggest, but not change anything")
    if category in ALWAYS_ASK and decision == "allow" and op != "read":
        decision = "ask"
    if category == "messaging" and decision == "deny" and s.mode != "restricted" and level != "off":
        decision = "ask"
    reason = {"allow": "allowed", "ask": "needs your approval", "deny": "not allowed"}[decision]
    return Verdict(decision, f"{CATEGORIES[category]}: {reason} ({s.mode} mode"
                   + (f", set to {level}" if level != "default" else "") + ")")


def summary(s: AgentSettings) -> dict[str, dict[str, str]]:
    """For Settings and the model's instructions: what each category allows right now."""
    out = {}
    for cat, label in CATEGORIES.items():
        out[cat] = {"label": label, "level": s.permissions.get(cat, "default"),
                    **{op: decide(s, cat, op).decision for op in ("read", "write")}}
    return out
