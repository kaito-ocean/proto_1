# Changelog

## v1.1.0 — 2026-11-27
**Google Calendar.**
- Connect your Google account (secure browser sign-in; access key kept in the Keychain; disconnect anytime).
- Calendar section with Day / Week / Month views of Google events, local events and class times; choose calendars;
  automatic and manual sync; works offline from the last sync.
- Create, edit and delete Google events (repeat, reminders, guests, all-day, this event vs whole series).
- Find time: ranked free slots from your calendars and scheduling preferences (working / study / gym hours,
  blocked times, buffer, available days). Week overview: load, deadlines, whether it fits, suggestions.
- Assistant: understands calendar requests ("gym tomorrow at 6", "how busy am I", "find 2 hours to study",
  "move my dentist to 3", "plan my week"), always via confirm cards, never inventing free time.
- Settings: Google Calendar and Scheduling sections.

## v1.0.0 — 2026-11-26
First complete version of sudoAI.

- **Assistant** (Ollama, local): streaming chat, conversations, Markdown, 21 tools that read your
  data; every change is a Confirm/Cancel card. Memory you can review. Calls you by your name.
- **Dashboard**: greeting, today's schedule and free time, tasks needing attention, habits,
  upcoming assignments, weekly insights.
- **Tasks, Schedule, School, Notes, Habits, Goals**: full create/edit/search; class times from
  courses; overlap highlighting; streaks and habit calendar.
- **Reminders**: assignments due, overdue tasks, events, habits, daily planning (bell icon).
- **Notion**: Keychain token, search, import, database mapping, push sync without duplicates.
- **Mac app**: native SwiftUI, starts and stops its own backend, installs from a DMG.
- **Interface**: one background colour with grey section lines; reminders in a resizable side panel;
  "Create new" in the centre of the top bar; page buttons and search inside each page; editors with
  short labels and hint text; double-clicking the top bar fills the screen; app renamed to sudoAI.
- **v1 polish**: time zone, week start and date format now apply to every screen (not just the
  assistant); reminder count checked once a minute instead of on every screen switch; About
  section with versions, data folder and logs; Settings pinned to the sidebar bottom; larger send
  button; fixed text fields that were hidden in Settings forms.
