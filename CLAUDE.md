# proto_1 — notes for Claude

Local-first Mac app: SwiftUI front end (`macos/`) + FastAPI backend (`backend/`), packaged into /Applications/proto_1.app.

## Build, test, install
- `scripts/build_backend.sh && scripts/build_app.sh && scripts/install_app.sh` (backend tests run first and abort on failure).
- Backend tests: `cd backend && .venv/bin/python -m pytest -q`. Swift tests: `cd macos && swift test`.
- Swift contract fixtures (`macos/Tests/.../Fixtures`) come from the real backend; regenerate them when API shapes change.
- Web app (`web/`, React + OpenUI, replacing the SwiftUI pages in phases; the AI Assistant page is first):
  `cd web && npm run build`. `npm run prompt` regenerates `backend/app/services/openui/web_prompt.txt` from the
  component library; run it (and `npm run spec`) whenever `web/src/lib/openui.tsx` changes. The backend serves the
  build at `/app`; the Mac app shows it in a web view and injects the token (never in a URL).
- Web pages are OpenUI Lang programs (`web/src/pages/programs.ts`, routed by `#/name`) whose `Query`/`Mutation`
  call data tools: `backend/app/services/openui/page_data.py` ↔ `web/src/lib/data-tools.json` (a test keeps them
  equal; run `npm run prompt` after changing either). Data tools never delete; edit/delete for built-in pages go
  through `PAGE_ACTIONS` (`/page-actions/…`), which AI dashboards can't reach.

## UI rules (required)
- Follow **docs/DESIGN_SYSTEM.md**. Use the tokens in `Shared/Theme.swift` (colours) and `Shared/Components.swift`
  (Space, Radius, IconSize, Layout, SheetWidth, Font styles) — no hard-coded colours, paddings or corner radii.
- Use the shared components (`Card`, `PageActions`, `PageScroll`, `PageTabs`, `StatTile`/`StatRow`, `StatusBadge`,
  `IconButton`, `EmptyState`, `LoadingState`, `ErrorBanner`, `SearchField`, `.primaryAction()`…) instead of
  styling new versions. If a pattern is missing, add it to `Components.swift` and document it.
- Meaning colours: success / warning / danger / info only for those meanings.
- Graphs and calendar/schedule blocks use only the 10-colour data palette (`EventColor.blue … .lime`,
  `EventColor.series(n)`); always give Swift Charts a `chartForegroundStyleScale` from it.
- Every page: actions row at the top (one primary button), content in cards, the same empty/loading/error states.
- In a sidebar `List`, `.tag()` must be the last modifier on a row or selection stops working.

## Other conventions
- Never put secrets in chat or code; they live in the Keychain and are handed to the backend at launch.
- Agent permissions are enforced in the backend (`backend/app/agent/permissions.py`), never only in prompts.
- Commit messages end with the Co-Authored-By line; push only when asked.

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues for kaito-ocean/proto_1, used through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default triage labels: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root, created only when a term or decision is settled. See `docs/agents/domain.md`.
