"""Agent settings (Settings → Agent). Stored like the app's other settings, validated on every save."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.services.settings import _load, _save

KEY = "agent"
def workspace() -> Path:
    """The agent's own folder (read/write by default). PROTO_1_AGENT_WORKSPACE overrides it (tests)."""
    return Path(os.environ.get("PROTO_1_AGENT_WORKSPACE") or Path.home() / "Documents" / "proto_1 Agent")

Mode = Literal["observer", "assistant", "autonomous", "restricted"]
Level = Literal["default", "off", "ask", "allow"]

CATEGORIES: dict[str, str] = {
    "internet": "Internet search (web, papers, videos)",
    "browser": "Reading webpages and PDFs",
    "file_read": "Reading files in allowed folders",
    "file_write": "Creating and editing files in read/write folders",
    "deletion": "Moving files to the Trash",
    "scripts": "Running approved scripts and programs",
    "terminal": "Running allow-listed commands",
    "apps": "Controlling other apps (keyboard, mouse, menus)",
    "calendar": "Changing the calendar",
    "personal_data": "Changing tasks, habits, goals, notes and school items",
    "notion": "Changing Notion",
    "canvas": "Reading Canvas",
    "telegram": "Reading Telegram groups",
    "messaging": "Sending you messages",
    "system": "Changing app or system settings",
}


class Folder(BaseModel):
    path: str
    mode: Literal["read", "readwrite", "restricted"] = "read"

    @field_validator("path")
    @classmethod
    def _abs(cls, v: str) -> str:
        p = Path(v).expanduser()
        if not p.is_absolute():
            raise ValueError("Use a full folder path")
        if str(p.resolve()) in ("/", str(Path.home().resolve())):
            raise ValueError("Pick a specific folder, not the whole disk or your entire home folder")
        return str(p)


class Limits(BaseModel):
    max_pages: int = Field(default=8, ge=1, le=100)          # webpages read per task
    max_tool_calls: int = Field(default=15, ge=1, le=200)
    max_minutes: int = Field(default=10, ge=1, le=240)
    page_window: int = Field(default=3, ge=1, le=3)          # pages kept in working memory (hard max 3)
    max_background: int = Field(default=1, ge=1, le=2)       # tasks running at the same time
    command_timeout: int = Field(default=30, ge=5, le=300)   # seconds per script / command


class Discovery(BaseModel):
    enabled: bool = True
    every_hours: float = Field(default=2, ge=0.5, le=168)
    interests: list[str] = Field(default_factory=lambda: ["AI and autonomous agents", "Hockey and fitness",
                                                          "My school subjects", "Reading and books"])
    threshold: int = Field(default=7, ge=1, le=10)           # keep only discoveries scored at least this
    light_model: bool = True                                 # background work uses the lightest chat model
    digest: Literal["daily", "weekly"] = "daily"


class Notify(BaseModel):
    approvals: bool = True
    discoveries: bool = True
    research_done: bool = True
    failures: bool = True
    max_per_day: int = Field(default=8, ge=1, le=50)
    quiet_start: str = "22:00"
    quiet_end: str = "07:00"
    telegram_approvals: bool = True

    @field_validator("quiet_start", "quiet_end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", v):
            raise ValueError("Use 24-hour HH:MM")
        return v


class Rules(BaseModel):
    personal_rules: str = Field(default="", max_length=4000)
    guidelines: str = Field(default="", max_length=4000)
    research_preferences: str = Field(default="", max_length=4000)
    priorities: str = Field(default="", max_length=4000)
    restrictions: str = Field(default="", max_length=4000)


class AgentSettings(BaseModel):
    enabled: bool = True
    mode: Mode = "assistant"
    permissions: dict[str, Level] = Field(default_factory=dict)  # per-category override of the mode
    folders: list[Folder] = Field(default_factory=lambda: [Folder(path=str(workspace()), mode="readwrite")])
    workspace_free: bool = True  # creating new files inside the agent's own workspace never needs approval
    limits: Limits = Field(default_factory=Limits)
    discovery: Discovery = Field(default_factory=Discovery)
    notify: Notify = Field(default_factory=Notify)
    rules: Rules = Field(default_factory=Rules)
    allowed_commands: list[str] = Field(default_factory=lambda: [
        "ls", "wc", "head", "tail", "date", "cal", "du", "file", "mdls", "sw_vers", "uptime", "pandoc", "textutil"])
    app_control: bool = False                                    # off until the user turns it on
    allowed_apps: list[str] = Field(default_factory=list)       # app control only in these apps (empty = any, with approval)
    blocked_domains: list[str] = Field(default_factory=list)
    briefing_insights: bool = True                               # add conflicts, priorities and discoveries to briefings

    @field_validator("permissions")
    @classmethod
    def _cats(cls, v: dict) -> dict:
        unknown = set(v) - set(CATEGORIES)
        if unknown:
            raise ValueError(f"Unknown permission categories: {', '.join(sorted(unknown))}")
        return v

    @field_validator("allowed_commands")
    @classmethod
    def _cmds(cls, v: list[str]) -> list[str]:
        out = []
        for c in v:
            c = c.strip()
            if not re.match(r"^[A-Za-z0-9._+-]{1,40}$", c):
                raise ValueError(f"“{c}” isn't a plain command name (no paths, spaces or symbols)")
            if c in BLOCKED_COMMANDS:
                raise ValueError(f"“{c}” can't be allow-listed: it can run other programs, delete data or change the system")
            out.append(c)
        return sorted(set(out))


# Commands that could escape the sandbox (run arbitrary code, delete, escalate, change the system, reach the
# network around the browsing gate). They can never be allow-listed.
BLOCKED_COMMANDS = {
    "sh", "bash", "zsh", "fish", "csh", "tcsh", "ksh", "dash", "env", "xargs", "sudo", "su", "doas", "rm", "rmdir",
    "srm", "dd", "mkfs", "diskutil", "launchctl", "defaults", "osascript", "open", "python", "python3", "perl",
    "ruby", "node", "php", "curl", "wget", "nc", "ncat", "ssh", "scp", "sftp", "rsync", "ftp", "telnet", "git",
    "brew", "pip", "pip3", "npm", "npx", "softwareupdate", "installer", "chmod", "chown", "chflags", "kill",
    "killall", "pkill", "shutdown", "reboot", "halt", "crontab", "at", "systemsetup", "networksetup", "scutil",
    "security", "spctl", "csrutil", "nvram", "pmset", "tccutil", "find", "awk", "sed", "vim", "vi", "nano", "emacs",
    "screen", "tmux", "script", "nohup", "time", "watch", "timeout", "exec", "eval", "source", "mv", "cp", "ln",
    "tee", "touch", "mkdir",
}


def get(db: Session) -> AgentSettings:
    try:
        return AgentSettings(**_load(db, KEY))
    except ValueError:
        return AgentSettings()


def save(db: Session, patch: dict) -> AgentSettings:
    current = get(db).model_dump()
    for k, v in patch.items():  # nested sections merge, so saving one field never resets the rest
        if isinstance(v, dict) and isinstance(current.get(k), dict) and k != "permissions":
            current[k] = {**current[k], **v}
        else:
            current[k] = v
    merged = AgentSettings(**current)
    _save(db, KEY, merged.model_dump())
    return merged
