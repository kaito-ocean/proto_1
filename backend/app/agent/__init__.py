"""The autonomous agent: a planning/acting loop over a permission-checked tool system.

Layers (each enforced in code, never only in the prompt):
- settings.py     what the user allows (mode, per-category permissions, folders, limits, rules)
- permissions.py  the single decision point: allow / ask (approval queue) / deny
- web.py          the only way the agent reaches the internet (sequential, max 3 pages kept, logged)
- files.py        folder sandbox (read-only / read-write / restricted), trash instead of delete
- execution.py    approved scripts, allow-listed commands and macOS app control
- tools.py        the agent's tool registry (its own tools + the app's existing tools)
- runner.py       the loop: plan → act → observe → adjust, with checkpoints, limits, approvals and resume
- journal.py      journal entries, research notes (with revisions), reports and sources
- scheduler.py    background schedules (discovery, digests, deadline checks, monitoring)
"""
