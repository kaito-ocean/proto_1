"""Running things on the Mac — separate from ordinary tools, and never a shell.

- Approved scripts and programs: the Programs list in Settings (fixed path and arguments; Python scripts too).
- Allow-listed commands: a command name from Settings → Agent plus plain arguments. No shell, so no pipes,
  redirection, globbing or chaining; arguments that look like paths must be inside folders the agent may read;
  runs in the agent workspace with a minimal environment, a timeout and capped output. Commands that could run
  other code, delete, escalate or reach the network can never be allow-listed (settings.BLOCKED_COMMANDS).
- App control (macOS Accessibility via System Events): open/activate apps, type text, press keys, click menu items.
  Off by default; every action needs approval (permissions.ALWAYS_ASK).
"""

from __future__ import annotations

import asyncio
import re
import shutil
from pathlib import Path

from app.agent import files
from app.agent.settings import BLOCKED_COMMANDS, AgentSettings, workspace

SAFE_PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/usr/local/bin"
MAX_OUT = 6000


class ExecError(Exception):
    pass


async def _run(argv: list[str], timeout: int, cwd: Path | None = None) -> dict:
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, cwd=str(cwd) if cwd else None,
            env={"PATH": SAFE_PATH, "HOME": str(Path.home()), "LANG": "en_US.UTF-8"})
    except OSError as e:
        raise ExecError(f"Couldn't start {argv[0]} ({e.strerror or e})")
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        code = proc.returncode
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {"exit_code": None, "timed_out": True, "output": f"Stopped after {timeout} seconds"}
    text = out.decode(errors="replace").strip()
    return {"exit_code": code, "timed_out": False,
            "output": (text[-MAX_OUT:] if len(text) > MAX_OUT else text)}


def check_command(s: AgentSettings, command: str, args: list[str]) -> list[str]:
    name = command.strip()
    if "/" in name or name not in s.allowed_commands:
        raise ExecError(f"“{name}” isn't an allowed command. Allowed: {', '.join(s.allowed_commands) or 'none'} "
                        "(Settings → Agent → Commands)")
    if name in BLOCKED_COMMANDS:
        raise ExecError(f"“{name}” can never be run by the agent")
    exe = shutil.which(name, path=SAFE_PATH)
    if not exe:
        raise ExecError(f"“{name}” isn't installed on this Mac")
    if len(args) > 20:
        raise ExecError("Too many arguments")
    clean = []
    for a in args:
        if len(a) > 500 or "\0" in a or "\n" in a:
            raise ExecError("Arguments must be short, single-line text")
        if a.startswith(("/", "~", "..", "./")) or ("/" in a and not a.startswith("-")):
            a = str(files.resolve(s, a, "read"))  # any path must be in a readable folder
        clean.append(a)
    return [exe, *clean]


async def run_command(s: AgentSettings, command: str, args: list[str]) -> dict:
    argv = check_command(s, command, args)
    files.ensure_workspace()
    return {"command": " ".join([command, *args]), **await _run(argv, s.limits.command_timeout, cwd=workspace())}


# ---------------------------------------------------------------- app control (AppleScript / System Events)

def _as(text: str) -> str:
    """A string literal for AppleScript (escapes backslashes and quotes; no way to break out)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


APP_NAME = re.compile(r"^[\w .&'()+-]{1,60}$")
KEYS = {"return": 36, "enter": 76, "tab": 48, "space": 49, "delete": 51, "escape": 53, "left": 123, "right": 124,
        "down": 125, "up": 126, "home": 115, "end": 119, "pageup": 116, "pagedown": 121}
MODS = {"cmd": "command down", "command": "command down", "shift": "shift down", "option": "option down",
        "alt": "option down", "control": "control down", "ctrl": "control down"}


def _check_app(s: AgentSettings, app: str) -> str:
    app = app.strip()
    if not APP_NAME.match(app):
        raise ExecError("That doesn't look like an app name")
    if s.allowed_apps and app.lower() not in {a.lower() for a in s.allowed_apps}:
        raise ExecError(f"The agent may only control: {', '.join(s.allowed_apps)} (Settings → Agent)")
    if app.lower() in {"terminal", "iterm", "iterm2", "system settings", "system preferences", "keychain access",
                       "script editor", "automator", "shortcuts", "activity monitor", "disk utility", "proto_1"}:
        raise ExecError(f"For safety the agent can't control {app}")
    return app


async def accessibility_ok() -> bool:
    r = await _run(["/usr/bin/osascript", "-e", 'tell application "System Events" to get UI elements enabled'], 10)
    return r["exit_code"] == 0 and r["output"].strip() == "true"


async def app_action(s: AgentSettings, action: str, app: str, text: str | None = None, key: str | None = None,
                     modifiers: list[str] | None = None, menu: list[str] | None = None) -> dict:
    app = _check_app(s, app)
    if action == "open":
        r = await _run(["/usr/bin/open", "-a", app], 20)
        if r["exit_code"] != 0:
            raise ExecError(f"Couldn't open {app}: {r['output'][:200]}")
        return {"opened": app}
    if not await accessibility_ok():
        raise ExecError("macOS hasn't given proto_1 Accessibility access. Allow it in System Settings → Privacy & "
                        "Security → Accessibility, then try again.")
    script = [f"tell application {_as(app)} to activate", "delay 0.3", 'tell application "System Events"']
    if action == "type":
        if not text or len(text) > 2000:
            raise ExecError("Give the text to type (up to 2000 characters)")
        script.append(f"keystroke {_as(text)}")
    elif action == "key":
        k = (key or "").lower()
        mods = [MODS[m.lower()] for m in (modifiers or []) if m.lower() in MODS]
        using = f" using {{{', '.join(mods)}}}" if mods else ""
        if k in KEYS:
            script.append(f"key code {KEYS[k]}{using}")
        elif len(k) == 1:
            script.append(f"keystroke {_as(k)}{using}")
        else:
            raise ExecError("Unknown key")
    elif action == "menu":
        if not menu or len(menu) not in (2, 3):
            raise ExecError("Give a menu path like [\"File\", \"Export…\"] (2 or 3 levels)")
        if len(menu) == 2:
            item = f"menu item {_as(menu[1])} of menu {_as(menu[0])}"
        else:
            item = f"menu item {_as(menu[2])} of menu {_as(menu[1])} of menu item {_as(menu[1])} of menu {_as(menu[0])}"
        script.append(f"tell process {_as(app)} to click {item} of menu bar item {_as(menu[0])} of menu bar 1")
    else:
        raise ExecError("Unknown action (use open, type, key or menu)")
    script.append("end tell")
    argv = ["/usr/bin/osascript"]
    for line in script:
        argv += ["-e", line]
    r = await _run(argv, 20)
    if r["exit_code"] != 0:
        raise ExecError(f"The app didn't accept that: {r['output'][:200]}")
    return {"app": app, "action": action, "done": True}
