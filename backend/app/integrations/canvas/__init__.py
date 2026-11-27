"""Canvas LMS integration (read-only).

auth.py         base URL validation + pluggable auth (personal access token now; OAuth2 can be added later)
client.py       REST client: Bearer header, Link-header pagination, retries, rate limits, readable errors
html_text.py    Canvas HTML → plain text (stdlib only)
syllabus.py     syllabus text → sections and structured facts (only what the text states)
sync_service.py full + incremental sync into the canvas_* tables, deadline change tracking, history
academic.py     the read functions the assistant, the API and Telegram use (served from the local copy)
state.py        what the backend keeps in memory: credentials, client, sync service

Nothing here submits, edits, enrolls or messages: the client only exposes GET requests.
"""
