# Connecting Google Calendar

proto_1 talks to Google Calendar with Google's official API. Your Google password never touches the app:
you sign in on Google's own page in your browser, and proto_1 receives a revocable access key that is stored
in your Mac's **Keychain** (never in the database, never shown to the AI model).

Permissions requested (nothing more):

| Scope | Allows |
|---|---|
| `calendar.events` | view and edit events on your calendars (incl. repeating events) |
| `calendar.calendarlist.readonly` | see which calendars you have |
| `calendar.freebusy` | check when you're busy |

proto_1 deliberately does **not** ask for full calendar access (which could delete whole calendars or change sharing).

## 1. Google Cloud project (once)
1. Go to <https://console.cloud.google.com> and create a project (or use your existing one).
2. **APIs & Services → Library →** search "Google Calendar API" → **Enable**.

## 2. Consent screen (Google Auth Platform)
1. **Branding:** app name (e.g. "proto_1"), your email as support and developer contact.
2. **Audience:** *External* (for a personal Google account).
   - **Test users:** add the Google account you'll connect.
   - **Publishing status:**
     - *Testing*: only test users can connect, and **Google expires the connection every 7 days** — you'll
       have to reconnect weekly.
     - *In production* (without verification, fine for personal use): no weekly expiry. When connecting you'll
       see "Google hasn't verified this app" → **Advanced → Go to proto_1 (unsafe)**. That warning is expected
       for a personal project you created yourself.
3. **Data access → Add or remove scopes:** add exactly the three scopes above.

> Use a **personal** Google account. A school- or work-managed account may block third-party apps, and its
> calendar may contain other people's information that shouldn't go into a personal app — ask your IT team first.

## 3. OAuth client (once)
**Clients → Create client →** type **Desktop app** → Create → **Download JSON**
(`client_secret_….apps.googleusercontent.com.json`).

Keep this file **out of the project folder and out of git** (the repo ignores `client_secret*.json` anyway).
For desktop apps Google doesn't treat the client secret as truly confidential, but don't share it; if it was
exposed you can add a new secret and delete the old one in the client's page.

## 4. Connect in proto_1
1. **Settings → Google Calendar → Import Client File…** → choose the downloaded JSON.
   It's validated and saved to your Keychain; you can delete the download afterwards.
2. **Connect Google Account** → your browser opens Google's sign-in → choose your account → allow all three
   permissions (leave the checkboxes ticked) → you'll see "Google Calendar connected" → return to proto_1.
3. Your calendars appear in **Calendar**; pick which ones to show from the **Calendars** menu.

## Using it
- **Calendar** (sidebar): Day, Week and Month views. Google events use their calendar's colour; all-day events
  sit in a row under the dates. **Calendars** menu: choose which calendars proto_1 shows and uses.
  The sync button refreshes now; proto_1 also syncs every 5 minutes and whenever you open the calendar or chat.
- Click an event for details → **Edit…** / **Delete…** (repeating events ask: this event or the whole series).
- **New event** (or double-click a time) adds to Google when connected; choose *This Mac only* to keep it local.
- **Find time**: duration + kind (study / gym / anything) → ranked free slots → **Add…**.
- **Week overview**: busy vs free per day, what's due, whether it fits, and checked suggestions.
- **Assistant** examples: "Schedule a gym session tomorrow at 6 PM", "How busy am I tomorrow?",
  "Find a two-hour window for studying this week", "Move my dentist appointment to 3 PM",
  "Cancel my Spanish class", "When am I free after 4 PM?", "Analyze my upcoming week and help me plan it".
  Changes appear as **Confirm / Cancel** cards that show overlaps and invitations; nothing changes in Google
  until you confirm (creating can skip confirmation if you turn that off in Settings → Scheduling;
  changes and deletions always ask).

## Scheduling preferences (Settings → Scheduling)
Free time only counts inside your **working hours** (or **study / gym hours** for those activities), on your
**available days**, minus **blocked times** and a **buffer** around other events. Also: default calendar,
default event length, shortest useful free block, and whether the assistant must ask before creating events.

## If Google is unavailable
proto_1 keeps working: it shows the last synced events (with a note), finds free time from them, and tells you
what went wrong. Changes need Google to be reachable and are only reported as done after Google confirms.

## 5. Disconnect
**Settings → Google Calendar → Disconnect…** revokes proto_1's access at Google and removes the key from your
Keychain. Your Google events aren't touched. You can also remove access from Google's side at
<https://myaccount.google.com/permissions>. **Client File → Remove…** also deletes the imported client file.

## Troubleshooting
| Message / symptom | Cause and fix |
|---|---|
| "Access blocked: … has not completed the Google verification process" | Your account isn't a **test user** (Testing mode). Add it under Audience → Test users. |
| "Google hasn't verified this app" | Expected for an unverified personal app in production: Advanced → continue. |
| "Some permissions weren't granted" | You unticked a checkbox on Google's page. Connect again and allow all three. |
| "Google access expired or was revoked" | 7-day expiry in Testing mode, you removed access, or a password/security change. Click **Reconnect**. |
| "Google rejected the client file" | The client was deleted or its secret changed. Download the JSON again and **Client File → Replace…**. |
| "redirect_uri_mismatch" | The client isn't a *Desktop app* client. Create a Desktop app client and import its JSON. |
| "This is a Web application client" | Same fix: create a **Desktop app** client. |
| Browser shows "can't connect to localhost" | proto_1 must be running while you sign in; start it and connect again. |
| "Access blocked: admin_policy_enforced" | A school/work account whose admin blocks third-party apps. Use a personal account. |

## Testing (developers)
`cd backend && uv run pytest` runs the whole Google flow (sign-in with PKCE, token refresh, revocation, sync,
events, free/busy, repeating events, time zones/DST, rate limits) against an in-memory fake of Google's API —
no Google account needed.
