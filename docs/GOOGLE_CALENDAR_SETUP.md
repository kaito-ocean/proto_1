# Connecting Google Calendar

sudoAI talks to Google Calendar with Google's official API. Your Google password never touches the app:
you sign in on Google's own page in your browser, and sudoAI receives a revocable access key that is stored
in your Mac's **Keychain** (never in the database, never shown to the AI model).

Permissions requested (nothing more):

| Scope | Allows |
|---|---|
| `calendar.events` | view and edit events on your calendars (incl. repeating events) |
| `calendar.calendarlist.readonly` | see which calendars you have |
| `calendar.freebusy` | check when you're busy |

sudoAI deliberately does **not** ask for full calendar access (which could delete whole calendars or change sharing).

## 1. Google Cloud project (once)
1. Go to <https://console.cloud.google.com> and create a project (or use your existing one).
2. **APIs & Services → Library →** search "Google Calendar API" → **Enable**.

## 2. Consent screen (Google Auth Platform)
1. **Branding:** app name (e.g. "sudoAI"), your email as support and developer contact.
2. **Audience:** *External* (for a personal Google account).
   - **Test users:** add the Google account you'll connect.
   - **Publishing status:**
     - *Testing*: only test users can connect, and **Google expires the connection every 7 days** — you'll
       have to reconnect weekly.
     - *In production* (without verification, fine for personal use): no weekly expiry. When connecting you'll
       see "Google hasn't verified this app" → **Advanced → Go to sudoAI (unsafe)**. That warning is expected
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

## 4. Connect in sudoAI
1. **Settings → Google Calendar → Import Client File…** → choose the downloaded JSON.
   It's validated and saved to your Keychain; you can delete the download afterwards.
2. **Connect Google Account** → your browser opens Google's sign-in → choose your account → allow all three
   permissions (leave the checkboxes ticked) → you'll see "Google Calendar connected" → return to sudoAI.
3. Your calendars appear in **Calendar**; pick which ones to show from the **Calendars** menu.

## 5. Disconnect
**Settings → Google Calendar → Disconnect…** revokes sudoAI's access at Google and removes the key from your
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
| Browser shows "can't connect to localhost" | sudoAI must be running while you sign in; start it and connect again. |
| "Access blocked: admin_policy_enforced" | A school/work account whose admin blocks third-party apps. Use a personal account. |

## Testing (developers)
`cd backend && uv run pytest` runs the whole Google flow (sign-in with PKCE, token refresh, revocation, sync,
events, free/busy, repeating events, time zones/DST, rate limits) against an in-memory fake of Google's API —
no Google account needed.
