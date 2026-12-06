# Telegram bot setup

proto_1 can answer you (and people you approve) in Telegram. The bot runs inside proto_1 on your Mac, so it is
online only while your Mac is on and proto_1 is open. Nothing on the internet connects to your Mac: proto_1 asks
Telegram for new messages ("long polling").

## 1. Create the bot
1. In Telegram, message **@BotFather** and send `/newbot`. Pick a name and a username ending in `bot`.
2. Copy the token it gives you. Treat it like a password: don't paste it into chats or files.

## 2. Connect it
1. proto_1 → **Settings → Telegram** → paste the token → **Save & Test**. It's stored in the macOS Keychain.
2. Send your bot any message from your own Telegram account.
3. Click **Refresh** under *Telegram owner*, then **This is me** next to your name.
   The owner is recognised only by the numeric id Telegram attaches to messages, never by name, and can only be
   set here in the Mac app.

## 3. Other people
- Anyone who messages the bot waits for approval. You get **Approve / Reject / Block** buttons in Telegram, and
  they appear in **Users** in the sidebar.
- Approved people are read-only and can ask one question every 30 seconds (you have no limit). Choose what they may ask about (deny by default): general AI questions,
  free/busy times, event details, tasks, academics, notes, group summaries, Notion. Only you can change anything,
  run programs or manage users.
- Owner commands (private chat only): `/pending`, `/users`, `/approve`, `/reject`, `/block`, `/unblock`,
  `/revoke`, `/permissions`, `/settings`, `/pause`, `/resume`, `/newchat`.

## 4. Groups
- Add the bot to a group. Groups you add are allowed automatically; groups someone else adds wait for you
  (Allow / Leave buttons, or Settings → Telegram → Telegram groups).
- Ask by mentioning it (`@yourbot question`) or replying to one of its messages. It replies to that message,
  starting with the person's name.
- In groups everyone sees the replies, so the bot uses only general knowledge and free/busy times, for you too,
  and can't change anything. Ask privately for anything personal.
- **Summaries:** with *Summaries* on (default when you allow a group), the group's text messages are kept for
  30 days and the group is told so. Ask in your private chat: "summarise Study group today". Turning Summaries
  off or removing the bot deletes what was kept. Approved people with the *group summaries* permission can
  summarise only groups they post in.
- To let the bot see every group message (needed for summaries), message @BotFather → `/setprivacy` → choose your
  bot → **Disable**. Messages that don't mention the bot are never answered.

## 5. Programs
Settings → **Programs** → *Add Program…* to approve an app or script. Then ask, here or in your private Telegram
chat, "open Spotify" or "run backup". The assistant can start only programs on that list, with the arguments
saved there (never a shell, never arguments from the chat), and you confirm every run. Never available to other
people or in groups.
