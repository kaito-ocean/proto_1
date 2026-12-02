# sudoAI — notes for Claude

Local-first Mac app: SwiftUI front end (`macos/`) + FastAPI backend (`backend/`), packaged into /Applications/sudoAI.app.

## Build, test, install
- `scripts/build_backend.sh && scripts/build_app.sh && scripts/install_app.sh` (backend tests run first and abort on failure).
- Backend tests: `cd backend && .venv/bin/python -m pytest -q`. Swift tests: `cd macos && swift test`.
- Swift contract fixtures (`macos/Tests/.../Fixtures`) come from the real backend; regenerate them when API shapes change.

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
