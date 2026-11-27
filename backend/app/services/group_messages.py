"""Stored Telegram group messages (only allowed groups with recording on), kept RETENTION_DAYS."""

import time
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import TelegramGroupMessage, utcnow

RETENTION_DAYS = 30
_last_purge = 0.0


def record(db: Session, chat_id: int, message_id: int, from_id: int | None, from_name: str | None, text: str) -> None:
    global _last_purge
    if not text.strip():
        return
    db.add(TelegramGroupMessage(chat_id=chat_id, message_id=message_id, from_id=from_id,
                                from_name=(from_name or "")[:120] or None, text=text[:4000]))
    try:
        db.commit()
    except IntegrityError:  # the same update delivered twice
        db.rollback()
    if time.monotonic() - _last_purge > 3600:
        purge(db)


def purge(db: Session) -> int:
    global _last_purge
    _last_purge = time.monotonic()
    n = db.execute(delete(TelegramGroupMessage)
                   .where(TelegramGroupMessage.created_at < utcnow() - timedelta(days=RETENTION_DAYS))).rowcount
    db.commit()
    return n or 0


def forget_group(db: Session, chat_id: int) -> None:
    db.execute(delete(TelegramGroupMessage).where(TelegramGroupMessage.chat_id == chat_id))
    db.commit()


def counts(db: Session) -> dict[int, int]:
    return dict(db.execute(select(TelegramGroupMessage.chat_id, func.count())
                           .group_by(TelegramGroupMessage.chat_id)).all())


def posted_in(db: Session, chat_id: int, telegram_user_id: int) -> bool:
    return db.scalar(select(TelegramGroupMessage.id).where(TelegramGroupMessage.chat_id == chat_id,
                                                           TelegramGroupMessage.from_id == telegram_user_id)
                     .limit(1)) is not None


def recent(db: Session, chat_id: int, hours: int, limit: int = 400) -> list[TelegramGroupMessage]:
    rows = db.scalars(select(TelegramGroupMessage)
                      .where(TelegramGroupMessage.chat_id == chat_id,
                             TelegramGroupMessage.created_at >= utcnow() - timedelta(hours=hours))
                      .order_by(TelegramGroupMessage.id.desc()).limit(limit))
    return list(reversed(list(rows)))
