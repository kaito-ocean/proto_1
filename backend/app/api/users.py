"""Users & permissions (owner only). Reachable only through the Mac app's authenticated local connection,
never from Telegram, so nobody else can change roles, permissions or the owner id."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AssistantUser, Conversation, Message, UserAccessLog, UserApprovalRequest
from app.db.session import get_db
from app.security import rbac
from app.security.rbac import CATEGORY_LABELS, Category, Principal

router = APIRouter(tags=["users"])


def _user_out(db: Session, u: AssistantUser, owner_id: int | None) -> dict:
    req = db.scalar(select(UserApprovalRequest).where(UserApprovalRequest.user_id == u.id)
                    .order_by(UserApprovalRequest.id.desc()))
    is_owner = u.telegram_user_id == owner_id
    return {"id": u.id, "telegram_user_id": u.telegram_user_id, "username": u.username, "display_name": u.display_name,
            "role": "super_user" if is_owner else u.role, "is_owner": is_owner,
            "categories": [] if is_owner else sorted(p.category for p in u.permissions),
            "approved_at": u.approved_at, "last_seen_at": u.last_seen_at, "created_at": u.created_at,
            "request": ({"first_message": req.first_message, "status": req.status, "created_at": req.created_at}
                        if req else None)}


@router.get("/users/categories")
def categories():
    return [{"key": c.value, "label": CATEGORY_LABELS[c]} for c in Category]


@router.get("/users")
def list_users(db: Session = Depends(get_db)):
    owner = rbac.get_owner_id(db)
    users = db.scalars(select(AssistantUser).order_by(AssistantUser.last_seen_at.desc().nullslast()))
    return [_user_out(db, u, owner) for u in users]


class ApproveIn(BaseModel):
    categories: list[Category] | None = None


class CategoriesIn(BaseModel):
    categories: list[Category]


def _done(db: Session, u: AssistantUser, op: str) -> dict:
    rbac.log_access(db, Principal.local_owner(), f"admin:{op}:{u.telegram_user_id}", True, "owner (Mac app)",
                    rbac.Perm.OWNER_ADMIN)
    db.refresh(u)
    return _user_out(db, u, rbac.get_owner_id(db))


@router.post("/users/{user_id}/approve")
def approve(user_id: int, data: ApproveIn | None = None, db: Session = Depends(get_db)):
    return _done(db, rbac.approve(db, user_id, data.categories if data else None), "approve")


@router.post("/users/{user_id}/reject")
def reject(user_id: int, db: Session = Depends(get_db)):
    return _done(db, rbac.reject(db, user_id), "reject")


@router.post("/users/{user_id}/block")
def block(user_id: int, db: Session = Depends(get_db)):
    return _done(db, rbac.block(db, user_id), "block")


@router.post("/users/{user_id}/unblock")
def unblock(user_id: int, db: Session = Depends(get_db)):
    return _done(db, rbac.unblock(db, user_id), "unblock")


@router.post("/users/{user_id}/revoke")
def revoke(user_id: int, db: Session = Depends(get_db)):
    return _done(db, rbac.revoke(db, user_id), "revoke")


@router.put("/users/{user_id}/permissions")
def set_permissions(user_id: int, data: CategoriesIn, db: Session = Depends(get_db)):
    return _done(db, rbac.set_categories(db, user_id, data.categories), "permissions")


@router.get("/users/{user_id}/conversation")
def conversation(user_id: int, limit: int = Query(default=200, ge=1, le=1000), db: Session = Depends(get_db)):
    """The user's chat with the assistant (their messages and the assistant's replies)."""
    conv_ids = [c.id for c in db.scalars(select(Conversation).where(Conversation.assistant_user_id == user_id))]
    msgs = db.scalars(select(Message).where(Message.conversation_id.in_(conv_ids),
                                            Message.role.in_(("user", "assistant")), Message.content != "")
                      .order_by(Message.id.desc()).limit(limit))
    from app.ai.agent import strip_note
    return [{"role": m.role, "content": strip_note(m.content), "created_at": m.created_at} for m in reversed(list(msgs))]


@router.get("/access-logs")
def access_logs(telegram_user_id: int | None = None, denied_only: bool = False,
                limit: int = Query(default=200, ge=1, le=2000), db: Session = Depends(get_db)):
    stmt = select(UserAccessLog).order_by(UserAccessLog.id.desc()).limit(limit)
    if telegram_user_id is not None:
        stmt = stmt.where(UserAccessLog.telegram_user_id == telegram_user_id)
    if denied_only:
        stmt = stmt.where(UserAccessLog.allowed.is_(False))
    return [{"telegram_user_id": l.telegram_user_id, "operation": l.operation, "permission": l.permission,
             "category": l.category, "allowed": l.allowed, "reason": l.reason, "created_at": l.created_at}
            for l in db.scalars(stmt)]


class OwnerIn(BaseModel):
    telegram_user_id: int | None = Field(default=None, gt=0, lt=10**15)


@router.get("/telegram/owner")
def get_owner(db: Session = Depends(get_db)):
    return {"telegram_user_id": rbac.get_owner_id(db)}


@router.put("/telegram/owner")
def set_owner(data: OwnerIn, db: Session = Depends(get_db)):
    """Only from the Mac app. There is no Telegram command for this, on purpose."""
    rbac.set_owner_id(db, data.telegram_user_id)
    rbac.log_access(db, Principal.local_owner(), "admin:set_owner", True, "owner (Mac app)", rbac.Perm.OWNER_ADMIN)
    return {"telegram_user_id": rbac.get_owner_id(db)}
