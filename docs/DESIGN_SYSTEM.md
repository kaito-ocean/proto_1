# proto_1 design system

One visual language for every screen of the Mac app. Code: `macos/Sources/PersonalAssistant/Shared/Theme.swift`
(colours) and `Shared/Components.swift` (tokens and components). **New UI uses these; it doesn't style things
from scratch.** If something is missing, add it here once and reuse it.

## Principles
- Dark theme first; Light mode works with the same tokens.
- Hierarchy through type, spacing and one accent — not extra borders, badges, icons or colours.
- Colours carry meaning and keep it on every page.
- Pages keep their own layout, but share the frame: actions row → content cards.

## Themes (`AppStyle`)
Settings → General → Appearance → Theme: **Default** (the standard look; Mode: System / Dark / Light) or
**Terminal** (amber phosphor on near-black, monospaced type, dashed outlines, square corners, faint CRT scanlines;
always dark) or **Orbit** (deep-space navy with glowing blue accents, rounded cards with a soft blue glow, a faint
starfield and nebula; always dark) or **Terminal Blue** (the Terminal look in Orbit's colours). Each theme is a
*look* (`AppStyle.isTerminal` / `isOrbit`: shapes, type, overlay) plus a *colour set* (`AppStyle.colors`:
standard / amber / space), so new themes can mix them. Every token below returns the active theme's value, and changing the theme re-renders the window,
so screens built from tokens and components follow automatically. Never hard-code a colour: it won't follow the
theme. `Theme.onAccent` is the text/icon colour on an accent fill. The main sidebar uses the app's own
`SidebarRow`s (not a system List), so its selection follows the theme.

## Colours (`Theme`)
| Token | Use |
|---|---|
| `background` | Window and page background (#1E222A dark) |
| `sidebar` | Main sidebar column (a step darker) |
| `surface` | Cards and panels (slightly lighter than the page) |
| `surfaceSecondary` | Things inside a card: rows, chips, inputs, nested tiles |
| `elevated` | Popovers and floating panels |
| `border` | Card outlines, list separators |
| `line` | Lines between page areas (toolbar, columns) |
| `textPrimary` / `textSecondary` / `textMuted` | Main text / supporting text / timestamps and hints |
| `accent` | The macOS accent (system blue): primary buttons, selection, links, progress |
| `success` | Done, healthy, on schedule |
| `warning` | Needs attention, paused, waiting, errors you can fix |
| `danger` | Overdue, failed, destructive |
| `info` | Neutral highlight (e.g. medium priority, info banners) |
| `ai` | Content written by the AI (insights, suggestions, AI status) — purple, only for AI-made content |
| `hover`, `selected`, `disabledOpacity` | Interaction states |

**Data palette (rule): every graph and every calendar/schedule block uses `EventColor` — nothing else.**
In order (series 1, 2, …): Blue `#3478F6` · Teal `#00A6A6` · Green `#34A853` · Amber `#F5B800` · Orange `#FF7A24` ·
Red `#F04452` · Purple `#A855F7` · Pink `#EC4899` · Indigo `#6366F1` · Lime `#84CC16` (Default theme). Terminal uses
brighter phosphor versions of the same hues (Orbit uses cool, slightly brighter versions defined in `EventColor`): `#6FA8FF · #34D1C4 · #6FDC8C · #FFB000 · #FF8A3D · #FF5A5F · #C084FC ·
#F472B6 · #8B8FFF · #A3E635`. Use the named colours (`EventColor.blue`…) or `EventColor.series(n)` for chart series
(set `chartForegroundStyleScale` so Swift Charts doesn't pick its own colours). The meaning colours come from the same
set: success = green, warning = orange, danger = red, info = blue, ai = purple (in Light mode, darker shades of those
hues, and in Dark mode lighter danger, info and ai, so all of them stay readable as text, ≥ 4.5:1). Text on a warning
fill is `onWarning`; text on a danger fill (the unread-reminders count on the bell) is `onDanger`, never white. Readable text uses `textPrimary`, `textSecondary` or `textMuted` only: never `.tertiary` and
never a lowered opacity (a past event is shown in `textSecondary` with a checkmark, not dimmed). Text on an `accent` fill is always `onAccent`, never white (the accent is light amber or blue
in Terminal and Orbit). Meaning colours are for meanings only: a source label or a neutral count stays neutral.
Reserved in calendar/schedule blocks: **green = free time**, **blue = sleep** (`EventColor.isSleep`), and red is never
given to an activity automatically; other activities and classes use teal, amber, orange, purple, pink, indigo, lime.

## Typography (`Font`)
| Style | Use |
|---|---|
| `.heroTitle` | Only the Dashboard greeting |
| `.pageTitle` | A large heading inside a page |
| `.sectionTitle` / `.cardTitle` | Card and section headings |
| `.rowTitle` | Main line of a list row |
| `.bodyText` | Body text |
| `.secondaryText` | Supporting sentences (with `.secondary`) |
| `.captionText` | Metadata, timestamps (with `.secondary` or `textMuted`) |
| `.label` | Form labels, small headings |
| `.overline` | Uppercase labels inside detail views (`Overline("Findings")`) |
| `.metric` / `.metricSmall` | Big numbers / numbers in rows (monospaced digits) |
| `.badge` | Status badges |
| `.smallText` | The smallest text: chart axes, hour labels |
| `.display` | One hero number per card (the temperature) |

The page title itself lives in the window toolbar (`.navigationTitle`).

## Spacing, radius, icons
- `Space`: `xxs 2 · xs 4 · sm 8 · md 12 · lg 16 · xl 24 · xxl 32`. No other numbers for padding or gaps
  (0 and 1 pt hairlines are fine). A value between two steps takes the larger one.
- `Layout.page` 24 (page margins), `Layout.gap` 16 (between cards), `Layout.cardPadding` 16,
  `Layout.listColumn` 300 (list in list + detail pages), `Layout.actionsHeight` 52,
  `Layout.readingWidth` 560 (longest line for paragraphs such as AI summaries), `Layout.maxContent` 1280: overview pages (`PageScroll`, Dashboard) stop there and sit centred on wide windows;
  give their `PageActions` `.pageWidth()` too so the buttons line up. List + detail pages and the calendar use the full width.
- `Radius`: `xs 2` (tiny marks: bars, heatmap cells) · `sm 6` (chips, small tiles) · `md 8` (rows, inputs, banners) · `lg 12` (cards; `Layout.radius`).
- `IconSize`: `small 11` · `regular 14` · `large 20` · `empty 30`; icon-only buttons are 26 × 26.
- `SheetWidth`: `form 480` (standard editors) · `wide 560` (long text).

## Page structure
1. **Actions row** — `PageActions { filters, tabs, search } trailing: { secondary buttons, one primary }`.
   Same height and margins on every page.
2. **Content** — `PageScroll { … }` (aligned with the actions row) or, for list + detail pages, an `HSplitView`
   whose list column is `Layout.listColumn` wide with the search field first and an icon button for "New".
3. **Stats** — `StatRow { StatTile(...) }` at the top of overview pages.
4. **Cards** — `Card(title:icon:actionTitle:action:)`; custom containers use `.cardBackground()`, nested tiles
   `.insetBackground()`, highlighted panels `.tintedPanel(color)`.

The Dashboard is the one page with an in-page heading (greeting + date) instead of an actions row.

## Components
| Component | Use |
|---|---|
| `Card` | Every boxed section; `plain: true` inside a popover (the popover is the surface) |
| `PageActions`, `PageTabs`, `PageScroll` | Page frame (see above) |
| `SectionHeader`, `Overline` | Headings inside pages and detail views |
| `StatTile`, `StatRow` | Numbers with a label (optional icon, ring, note, value colour) |
| `StatusBadge`, `PriorityBadge`, `StatusPill` (agent), `StatusDot` | Statuses |
| `LinkButton` | "All ›" links in card headers |
| `IconButton` | Icon-only actions (always with a tooltip) |
| `.primaryAction()` / `.secondaryAction()` / `.tertiaryAction()` | Button roles; `role: .destructive` for deleting |
| `LoadingLabel` | Button content with a spinner while working |
| `Banner`, `ErrorBanner` | Inline messages |
| `EmptyState`, `CardEmpty`, `LoadingState` | Empty and loading areas (pages, lists, cards) |
| `SearchField` | Every in-page search box |
| `ListColumn` | Optional wrapper for list columns |
| `.sheetTitle()`, `.confirmDelete()` | Sheet titles; delete confirmations (`action:` sets the button's verb when the menu said something else, e.g. "Remove" for "Remove from Library…") |
| `BottomBarButton` | Rows pinned to the bottom of a column |
| `SidebarRow` | Navigation rows (main sidebar, a page's navigation column): `count:` plain muted number, `badge:` attention pill, `iconColor:` (e.g. a project's colour) |
| `UndoToast` / `.undoToast($toast)` | Bottom message with Undo after completing, deleting or moving something; hides itself after 10 s |
| `Priority.tint` | Priority colour: Low/Normal neutral, High orange (`warning`), Urgent red (`danger`) — red only for Urgent/overdue |
| `EventColor.named(_:)` | Palette colour stored by name (To-Do projects), so it follows the theme |
| `AdaptiveColumns(weights:minColumnWidth:)` | Cards side by side when there's room, one column in a narrow window (no horizontal overflow); side by side, `fillHeight` cards share the row's height. Use instead of fixed-width `HStack` rows |
| `MetricChip` | Compact number with an icon or ring, for summary rows (Dashboard welcome); `StatTile` when a number needs its own card |
| `ProgressBar` | Thin bar for a share or progress (0…1) inside rows |
| `StatusChip` | Small clickable status (dot + icon + text) for a status strip; opens its controls (e.g. a popover) |
| `.pressable(_ label:) { }` | Anything drawn that opens or changes something on click (rows, calendar blocks, grid cells): Tab reaches it, Return/Space press it, VoiceOver calls it a button with `label`. Never a bare `.onTapGesture` |
| `.selectableRow(_:action:)` | A page's list row with the accent selection (uses `.pressable`) |

## Buttons
- One **primary** action per area (filled accent): "New Task", "New Event", "Save"… Title Case labels.
- **Secondary** (bordered) for other actions next to it; **tertiary** (plain accent text) for low-emphasis links.
- **Destructive** actions use `role: .destructive` and always confirm (`confirmDelete`).
- Icon-only buttons use `IconButton` (26 pt, hover highlight, tooltip); its `help` text is also the VoiceOver name, so say what it does ("Delete note", not "Trash"). Icon-only menus get `.help` and `.accessibilityLabel` too, and every picker, slider or date field with a hidden label still gets a real one.
- Standard control size everywhere; `.large` only for a screen's single main action (AI start/stop, habit timer).

## Forms and sheets
- Sheets: `Form { … }.formStyle(.grouped).frame(width: SheetWidth.form)` + `.sheetTitle("Edit Task")` +
  toolbar Cancel / Save (Save is the default action; disabled until valid).
- Validation messages go in an `ErrorBanner` at the bottom of the form.
- Settings pages are grouped `Form` sections with a header and a footer explanation; controls save on change.
- Toggles are switches on the right (`.trailingSwitch` outside forms).

## Icons
SF Symbols only, outline style by default (filled for selected/active states). Same symbol for the same idea
everywhere (e.g. `checklist` tasks, `flame` habits, `target` goals, `calendar` events, `cpu` agent). No decorative
icons on every row; one per card title at most.

## Navigation
Sidebar sections: **Today** (Dashboard, AI Assistant, Agent) · **Planning** (Calendar, Tasks, Habits, Goals) ·
**Knowledge** (Academics, Notes) · **People** (Users); Settings pinned at the bottom. Selected item: accent fill,
semibold label. Pages with sub-sections use `PageTabs` in the actions row.
Every page is also in the menu bar (`App/AppCommands.swift`): **Go** › pages (⌘1–⌘9 in sidebar order),
File › Create New (⌘N), app menu › Settings… (⌘,), View › Show Sidebar / Show Reminders (⌥⌘R). App-wide shortcuts
go there, not on toolbar buttons, so they can be found and work from any page.

## Keyboard and VoiceOver
- Everything clickable is reachable without a mouse: controls are `Button`s, drawn items use `.pressable`.
- A focusable sidebar draws no ring around the whole list; its selected row gets the system focus-ring outline
  (`SidebarRow(focused:)`) while the list has keyboard focus.
- Nothing is only in a hover tooltip (`.help`): text that matters is shown (wrapped, or a second line); `.help` may
  repeat a cut-off title. Charts get a VoiceOver summary, or are hidden from VoiceOver when a list beside them says
  the same.
- Actions shown only on hover also appear on keyboard focus, and in a context menu or `.accessibilityAction`.
- Colour is never the only signal: VoiceOver labels say the state ("done", "clashes with another event").

## Motion

- Motion respects Reduce motion (System Settings › Accessibility › Display). Wrap animations in
  `Motion.or(...)` (a short fade when it's on), use `.slideIn(from:)` / `.pop` instead of `.move` / `.scale`
  transitions, and stop repeating effects (`symbolEffect(.pulse…)`) with `\.accessibilityReduceMotion`.
- Keep motion short (under 0.3 s) and only for a change of state the Owner caused or is waiting on.
- **Press feedback:** custom clickable things (icon buttons, tiles, checkboxes, cards, text links) use
  `.buttonStyle(.press)`, never `.plain`: they shrink to 97 % and dim while held, so they answer on mouse-down.
- **Springs:** a click that ticks or toggles uses `Motion.toggle` (no wobble). Bouncy springs only for motion the
  user throws by dragging. Entrances grow from 90 % (`.pop`), never from nothing.
- **Keyboard moves don't animate:** moving the selection with arrow keys swaps content instantly; animate only a panel
  appearing or disappearing.

## States
- Loading: `LoadingState` for areas, `ProgressView().controlSize(.small)` inside buttons. Until the data has loaded,
  show `LoadingState`, never an empty state: "No tasks" must mean there are none, not that nothing loaded yet.
- Empty: `EmptyState` with a next step (button) when there is one.
- Errors: `ErrorBanner` near the place it happened, dismissible, with `onRetry:` ("Try Again") whenever the failed
  action can be run again. The message says what failed and what to do next, then the system detail in brackets:
  "Couldn’t mark “Pay rent” done. Try again in a moment. (…)". VoiceOver reads banners out when they appear.
- Lists that show only the first few items say how many more there are ("3 more in Goals").
- Disabled: native disabled controls; custom content uses `Theme.disabledOpacity`.
- Motion: only system transitions and `contentTransition(.numericText())` for changing numbers.
