"""Agent notifications: priorities, quiet hours, a daily cap and aggregation.

- urgent:  approvals and imminent deadlines — always delivered, even in quiet hours.
- normal:  completed research, failures, messages — delivered outside quiet hours, within the daily cap;
           otherwise they stay in the bell list (no banner/Telegram).
- low:     discoveries — never pushed one by one; they're consolidated into the digest report.
"""

from __future__ import annotations

from datetime import datetime, time

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agent import settings as agent_settings
from app.db.models import Notification, utcnow
from app.services.common import user_tz

PUSH_KINDS = {"agent_approval", "agent_done", "agent_failed", "agent_message", "agent_digest", "agent_alert"}


def in_quiet(db: Session, now: datetime | None = None) -> bool:
    n = agent_settings.get(db).notify
    local = (now or utcnow()).astimezone(user_tz(db)).time()
    a, b = time.fromisoformat(n.quiet_start), time.fromisoformat(n.quiet_end)
    return (a <= local or local < b) if a > b else (a <= local < b)


def _sent_today(db: Session) -> int:
    tz = user_tz(db)
    start = utcnow().astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
    return db.scalar(select(func.count(Notification.id)).where(Notification.kind.in_(PUSH_KINDS - {"agent_approval"}),
                                                              Notification.created_at >= start)) or 0


def send(db: Session, kind: str, key: str, title: str, body: str, priority: str = "normal",
         buttons: list | None = None, picture: dict | None = None) -> Notification | None:
    """picture: an OpenUI tree to send as a picture after the Telegram text (if pictures are on)."""
    """Create the bell entry; push to Telegram only when priority/quiet hours/cap allow. Deduplicated by key."""
    s = agent_settings.get(db).notify
    push = priority == "urgent" or (priority == "normal" and not in_quiet(db) and _sent_today(db) < s.max_per_day)
    n = Notification(kind=kind if push else f"{kind}_quiet"[:32], dedupe_key=key[:200], title=title[:300],
                     body=body, link="agent")
    db.add(n)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    if push:
        from app.services import assistant
        a = assistant.get_settings(db)
        if a.telegram and (kind != "agent_approval" or s.telegram_approvals):
            from app.channels.telegram.format import esc, md_to_html
            from app.services.openui.lang import plain_text
            assistant.OUTBOX.put(f"🤖 <b>{esc(title)}</b>\n{md_to_html(plain_text(body))}", buttons,
                                 picture=assistant.picture_for(db, picture, title))
    return n


def approval(db: Session, approval_id: int, task_title: str, summary: str, reason: str) -> None:
    s = agent_settings.get(db).notify
    if not s.approvals:
        return
    send(db, "agent_approval", f"agent-approval:{approval_id}", "Agent needs your approval",
         f"**{task_title}**\n{summary}\n_{reason}_", priority="urgent",
         buttons=[[{"text": "✅ Approve", "callback_data": f"agt:{approval_id}:a"},
                   {"text": "✖️ Reject", "callback_data": f"agt:{approval_id}:r"}]])
