# Daily Assistant (v2.2)

While proto_1 is open (window or menu bar), the assistant works through your day. Everything is set in
**Settings → Daily Assistant**.

## What it does

| | When | What |
|---|---|---|
| Morning briefing | at your morning time (default 07:30) | today's classes and events, what's due soon, exams this week, habits, one suggested focus |
| Evening review | at your evening time (default 21:00) | what got done, habits still open, tomorrow's schedule, what to prepare |
| Check-ins | every N hours inside a window (default every 3 h, 09:00–20:00) | one short, timely tip — or nothing, if there's nothing worth interrupting for |
| Study suggestions | when work is due within 48 h (adjustable) and nothing is planned for it | a free study slot with **Add / Skip** |
| Canvas updates | after a Canvas sync | new assignments, moved deadlines, posted grades |
| Clash warnings | today and tomorrow | two plans that overlap |

- **Check-in frequency:** "Every 3 hours" with − / + in half-hour steps (0.5 to 12 hours). The screen shows how many
  that makes per day. Check-ins happen at the window start + N hours, + 2N…, up to the window end.
- **Briefing times:** pick any time. A briefing missed by more than 3 hours (Mac asleep, proto_1 closed) is skipped
  rather than arriving late. **Send … Now** buttons let you try them.
- **Quiet hours** (default 22:30–07:00): no suggestions or check-ins, and reminders aren't sent to Telegram or as Mac
  notifications. Briefings still come at the times you chose.
- **Daily limit** (default 12) for suggestions + check-ins together.
- **Learning:** if you skip or ignore (no answer within 24 h) the last 5 study suggestions, they pause for a week and
  you're told; **Resume** is in Settings.
- With the morning briefing on, the old 08:00 "Plan your day" reminder is not sent (the briefing replaces it).

## Where it shows up

- The **bell** and a **Daily assistant** conversation in the AI Assistant screen (suggestions have Confirm / Cancel
  there; you can reply to a briefing to ask follow-ups).
- **Telegram** (if the bot is connected and you're set as owner): briefings, suggestions with **Add / Skip**
  buttons, and your regular reminders.
- **Mac notifications** (macOS asks once for permission).

Nothing is ever changed without you pressing Add / Confirm.

## Running in the background

- **Keep running in the menu bar when the window is closed** (on by default): closing the window leaves proto_1
  in the menu bar (✨ icon) with Open, Briefing now, Check in now and Quit. **Quit** stops everything.
- **Open proto_1 when I log in**: starts it automatically (macOS may ask you to allow it in System Settings → General →
  Login Items).
- Nothing runs while the Mac sleeps or after you quit.
