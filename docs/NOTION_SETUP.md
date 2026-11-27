# Connecting sudoAI to Notion

sudoAI talks to Notion through an **internal integration**: a private connection that belongs to
your workspace and can only see the pages you explicitly share with it.

## 1. Create the integration (once)
1. Open <https://www.notion.so/my-integrations> and click **New integration**.
2. Name it (e.g. "sudoAI"), pick your workspace, type **Internal**.
3. Under **Capabilities**, enable *Read content*, *Update content* and *Insert content*.
   User information isn't needed.
4. Save, then copy the **Internal Integration Secret** (starts with `ntn_`).

> Keep this token private. Don't paste it into chats, emails or code. If it is ever exposed,
> click **Refresh** next to it in Notion; the old one stops working immediately.

## 2. Give it access to pages and databases
The integration sees nothing until you share things with it:
1. Open a page or database in Notion.
2. Click **•••** (top right) → **Connections** → find your integration → **Confirm**.
3. Sharing a page also shares everything inside it, so sharing one parent page (e.g. "School")
   is often easiest.

## 3. Add the token in sudoAI
**Settings → Notion** → paste the token → **Save & Test**.
- The token is stored in your **macOS Keychain** and handed to the local backend at startup.
- It is never shown again, stored in the database, sent anywhere except Notion, or written to logs.
- After rebuilding the app, macOS may ask whether *PersonalAssistant* may use the Keychain item;
  choose **Always Allow**.

## 4. Link databases (optional, for sync)
In **Settings → Notion databases**, click **Link Database…** next to Tasks, Courses, Assignments,
Notes, Goals or Habits:
1. Pick a shared Notion database.
2. Map each app field to a column. sudoAI suggests matches by name; only the title is required.
   Only compatible column types are offered (e.g. a due date can only go to a *Date* column).
3. Save, then **Sync**.

How sync behaves:
- **One way:** app → Notion. Edits made in Notion aren't pulled back. To bring a Notion page into
  the app, use **Notes → Import from Notion** (makes a copy).
- **No duplicates:** each item remembers its Notion page. Re-syncing updates that page; unchanged
  items are skipped. If a page with the exact same title already exists, sudoAI links to it instead
  of creating a copy.
- **Deletions don't propagate:** deleting in the app doesn't delete in Notion; pages you delete in
  Notion are reported and not re-created.
- **Status columns:** Notion doesn't let apps add *Status* options. sudoAI looks for options like
  "Not started / In progress / Done" (or "To do", "Completed"…). If none match, that item is reported
  and you can add the option in Notion. *Select* columns get new options automatically.
- **Course links:** if Courses are synced and a Tasks/Assignments/Notes column is a *Relation* to
  that database, items are linked to their course page. Sync All does courses first for this reason.
- **Offline:** the app works fully without Notion. Sync simply reports the error.

## Technical notes
- API version pinned: `2025-09-03` (Notion's "data sources" model, which also works for databases
  with several data sources).
- Requests are spaced to ~3 per second and automatically retried on rate limits (`429`/`529`,
  honouring `Retry-After`) and temporary server errors.
- Limits handled: max 100 blocks per request, 2,000 characters per text run.
