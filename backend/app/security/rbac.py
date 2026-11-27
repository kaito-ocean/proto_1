"""Role-based access control for the assistant.

The model decides how to answer; this module decides what each person may access or do. Every tool call is
checked here immediately before it runs (see app.ai.tools.execute), using the verified numeric Telegram id.

Roles
- SUPER_USER: the configured owner id (or the owner using the Mac app). Computed, never stored.
- READ_ONLY: approved users; may read only the categories granted to them (deny by default).
- PENDING: waiting for approval; no AI access, no personal data.
- BLOCKED: ignored.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AssistantUser, Setting, UserAccessLog, UserApprovalRequest, UserPermission, utcnow
from app.services.common import Invalid, NotFound


class Role(str, enum.Enum):
    SUPER_USER = "super_user"
    READ_ONLY = "read_only"
    PENDING = "pending"
    BLOCKED = "blocked"


class Perm(str, enum.Enum):
    PUBLIC_READ = "PUBLIC_READ"          # general information
    OWNER_READ = "OWNER_READ"            # owner's personal information, owner only
    AUTHORIZED_READ = "AUTHORIZED_READ"  # readable by users granted the tool's category
    OWNER_WRITE = "OWNER_WRITE"          # create / edit / delete data
    OWNER_EXECUTE = "OWNER_EXECUTE"      # run programs or other consequential actions
    OWNER_ADMIN = "OWNER_ADMIN"          # users, permissions, integrations, settings


class Category(str, enum.Enum):
    GENERAL_AI = "general_ai"                        # chat with the AI at all
    CALENDAR_AVAILABILITY = "calendar_availability"  # free/busy only: no titles, places or descriptions
    CALENDAR_DETAILS = "calendar_details"            # event names, times, places
    TASKS = "tasks"                                  # tasks and deadlines
    ACADEMICS = "academics"                          # courses, assignments, exams
    NOTES_PERSONAL = "notes_personal"                # notes, habits and other personal information
    GROUP_SUMMARIES = "group_summaries"              # summaries of authorized Telegram groups
    INTEGRATIONS = "integrations"                    # Notion and other connected services


CATEGORY_LABELS = {
    Category.GENERAL_AI: "General AI questions",
    Category.CALENDAR_AVAILABILITY: "Calendar availability (free/busy only)",
    Category.CALENDAR_DETAILS: "Calendar event details",
    Category.TASKS: "Tasks and deadlines",
    Category.ACADEMICS: "University assignments and academics",
    Category.NOTES_PERSONAL: "Notes and personal information",
    Category.GROUP_SUMMARIES: "Telegram group summaries",
    Category.INTEGRATIONS: "Other connected integrations (Notion)",
}

OWNER_SETTING = "telegram_owner_id"
SHARE_SCHEDULE_SETTING = "share_schedule_with_approved"
SHARE_SCHEDULE_GROUPS_SETTING = "share_schedule_in_groups"
SHARE_SCHEDULE_PUBLIC_SETTING = "share_schedule_with_everyone"
SCHEDULE = frozenset({Category.CALENDAR_DETAILS, Category.CALENDAR_AVAILABILITY})


@dataclass(frozen=True)
class Principal:
    """Who is asking. Built only by the backend from verified data, never from message text."""
    role: Role
    telegram_user_id: int | None = None   # None = the owner using the Mac app
    user_id: int | None = None            # assistant_users.id
    categories: frozenset[Category] = field(default_factory=frozenset)
    display: str = "owner"
    group_chat_id: int | None = None      # set when asking inside a Telegram group: replies are seen by everyone
    group_extra: frozenset[Category] = field(default_factory=frozenset)  # owner allowed these in groups too

    @property
    def is_owner(self) -> bool:
        return self.role == Role.SUPER_USER

    @property
    def private(self) -> bool:
        """The owner in a private chat (or the Mac app): the only context where personal data may be shown."""
        return self.is_owner and self.group_chat_id is None

    @staticmethod
    def local_owner() -> "Principal":
        return Principal(role=Role.SUPER_USER, display="owner (Mac app)")


# ---------- owner id (changeable only from the Mac app's authenticated local API) ----------

def get_owner_id(db: Session) -> int | None:
    row = db.get(Setting, OWNER_SETTING)
    return int(row.value) if row and row.value is not None else None


def set_owner_id(db: Session, telegram_user_id: int | None) -> None:
    if telegram_user_id is not None and telegram_user_id <= 0:
        raise Invalid("A Telegram user id is a positive number")
    row = db.get(Setting, OWNER_SETTING)
    if row:
        row.value = telegram_user_id
    else:
        db.add(Setting(key=OWNER_SETTING, value=telegram_user_id))
    db.commit()


def schedule_shared(db: Session) -> bool:
    """Owner's choice (Mac app only): every approved person may see the calendar, event details included."""
    row = db.get(Setting, SHARE_SCHEDULE_SETTING)
    return bool(row and row.value)


def schedule_in_groups(db: Session) -> bool:
    """Owner's choice: event details may also be answered inside group chats (every member sees the reply)."""
    row = db.get(Setting, SHARE_SCHEDULE_GROUPS_SETTING)
    return bool(row and row.value)


def schedule_public(db: Session) -> bool:
    """Owner's choice: people waiting for approval may ask about the calendar too (and nothing else)."""
    row = db.get(Setting, SHARE_SCHEDULE_PUBLIC_SETTING)
    return bool(row and row.value) and schedule_shared(db)


def _set_flag(db: Session, key: str, on: bool) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = bool(on)
    else:
        db.add(Setting(key=key, value=bool(on)))
    db.commit()


def set_schedule_shared(db: Session, on: bool, in_groups: bool | None = None, everyone: bool | None = None) -> None:
    _set_flag(db, SHARE_SCHEDULE_SETTING, on)
    if in_groups is not None:
        _set_flag(db, SHARE_SCHEDULE_GROUPS_SETTING, in_groups)
    if everyone is not None:
        _set_flag(db, SHARE_SCHEDULE_PUBLIC_SETTING, everyone)


# ---------- resolving who's asking ----------

def register(db: Session, telegram_user_id: int, username: str | None = None, display_name: str | None = None,
             first_message: str | None = None) -> AssistantUser:
    """First contact creates a PENDING user plus an approval request. Updates names on later contact."""
    u = db.scalar(select(AssistantUser).where(AssistantUser.telegram_user_id == telegram_user_id))
    if u is None:
        u = AssistantUser(telegram_user_id=telegram_user_id, role=Role.PENDING.value)
        db.add(u)
        db.flush()
        if telegram_user_id != get_owner_id(db):
            db.add(UserApprovalRequest(user_id=u.id, first_message=(first_message or "")[:300] or None))
    u.username, u.display_name, u.last_seen_at = username, display_name, utcnow()
    db.commit()
    return u


def resolve(db: Session, telegram_user_id: int) -> Principal:
    """The principal for a verified Telegram id. Always reads the database: revocations apply immediately."""
    u = db.scalar(select(AssistantUser).where(AssistantUser.telegram_user_id == telegram_user_id))
    name = (u.display_name or u.username) if u else None
    extra = frozenset({Category.CALENDAR_DETAILS}) if schedule_shared(db) and schedule_in_groups(db) else frozenset()
    if telegram_user_id == get_owner_id(db):
        return Principal(role=Role.SUPER_USER, telegram_user_id=telegram_user_id, user_id=u.id if u else None,
                         display=name or "owner", group_extra=extra)
    if u is None:
        return Principal(role=Role.PENDING, telegram_user_id=telegram_user_id, display="unknown")
    role = Role(u.role) if u.role in (r.value for r in Role) and u.role != Role.SUPER_USER.value else Role.BLOCKED
    if role == Role.PENDING and schedule_public(db):
        # Not approved, but the owner lets anyone ask about the schedule: chat limited to the calendar.
        return Principal(role=Role.READ_ONLY, telegram_user_id=telegram_user_id, user_id=u.id,
                         categories=frozenset({Category.GENERAL_AI}) | SCHEDULE,
                         display=name or str(telegram_user_id), group_extra=extra)
    cats = frozenset(Category(p.category) for p in u.permissions if p.category in Category._value2member_map_) \
        if role == Role.READ_ONLY else frozenset()
    if Category.GENERAL_AI in cats and schedule_shared(db):
        cats |= SCHEDULE  # (in group chats, GROUP_SAFE still limits this to free/busy)
    return Principal(role=role, telegram_user_id=telegram_user_id, user_id=u.id, categories=cats,
                     display=name or str(telegram_user_id), group_extra=extra)


def in_group(principal: Principal, chat_id: int) -> Principal:
    """The same person, asking inside a group chat (where every reply is visible to all members)."""
    return replace(principal, group_chat_id=chat_id)


def refresh(db: Session, principal: Principal) -> Principal:
    """Re-read a Telegram principal from the database, keeping its context (private chat or group)."""
    if principal.telegram_user_id is None:
        return principal
    fresh = resolve(db, principal.telegram_user_id)
    return in_group(fresh, principal.group_chat_id) if principal.group_chat_id is not None else fresh


# In a group, everyone (the owner included) gets only what is safe to show to all members.
GROUP_SAFE = frozenset({Category.GENERAL_AI, Category.CALENDAR_AVAILABILITY})


# ---------- the decision ----------

def authorize(principal: Principal, permission: Perm, category: Category | None) -> tuple[bool, str]:
    if principal.group_chat_id is not None and principal.role in (Role.SUPER_USER, Role.READ_ONLY):
        if permission == Perm.PUBLIC_READ:
            ok = principal.is_owner or Category.GENERAL_AI in principal.categories
        elif permission == Perm.AUTHORIZED_READ and category in GROUP_SAFE | principal.group_extra:
            ok = principal.is_owner or (Category.GENERAL_AI in principal.categories and category in principal.categories)
        else:
            ok = False
        return (True, "group: safe to share") if ok else (False, "not available in group chats")
    if principal.role == Role.SUPER_USER:
        return True, "owner"
    if principal.role == Role.BLOCKED:
        return False, "blocked"
    if principal.role == Role.PENDING:
        return False, "waiting for the owner's approval"
    # READ_ONLY
    if Category.GENERAL_AI not in principal.categories:
        return False, "no access to the assistant"
    if permission == Perm.PUBLIC_READ:
        return True, "public"
    if permission == Perm.AUTHORIZED_READ and category is not None and category in principal.categories:
        return True, f"granted {category.value}"
    if permission == Perm.AUTHORIZED_READ:
        return False, f"not granted {category.value if category else 'this information'}"
    return False, "only the owner can do this"


def log_access(db: Session, principal: Principal, operation: str, allowed: bool, reason: str,
               permission: Perm | None = None, category: Category | None = None) -> None:
    db.add(UserAccessLog(telegram_user_id=principal.telegram_user_id, operation=operation[:100],
                         permission=permission.value if permission else None,
                         category=category.value if category else None, allowed=allowed, reason=reason[:300]))
    db.commit()


# ---------- user management (owner only: called from the Mac app API or owner Telegram commands) ----------

def _user(db: Session, user_id: int) -> AssistantUser:
    u = db.get(AssistantUser, user_id)
    if u is None:
        raise NotFound(f"User {user_id} not found")
    if u.telegram_user_id == get_owner_id(db):
        raise Invalid("The owner (Super User) can't be changed through user management.")
    return u


def _close_request(db: Session, u: AssistantUser, status: str) -> None:
    for r in db.scalars(select(UserApprovalRequest).where(UserApprovalRequest.user_id == u.id,
                                                          UserApprovalRequest.status == "pending")):
        r.status, r.decided_at = status, utcnow()


DEFAULT_GRANTS = (Category.GENERAL_AI,)  # approved users can chat; nothing personal until you grant it


def approve(db: Session, user_id: int, categories: list[Category] | None = None) -> AssistantUser:
    u = _user(db, user_id)
    u.role, u.approved_at = Role.READ_ONLY.value, utcnow()
    _close_request(db, u, "approved")
    db.commit()
    set_categories(db, user_id, list(categories) if categories is not None else list(DEFAULT_GRANTS))
    return u


def reject(db: Session, user_id: int) -> AssistantUser:
    u = _user(db, user_id)
    u.role = Role.BLOCKED.value
    u.permissions.clear()
    _close_request(db, u, "rejected")
    db.commit()
    return u


def block(db: Session, user_id: int) -> AssistantUser:
    u = _user(db, user_id)
    u.role = Role.BLOCKED.value
    db.commit()
    return u


def unblock(db: Session, user_id: int) -> AssistantUser:
    u = _user(db, user_id)
    u.role = Role.READ_ONLY.value if u.approved_at else Role.PENDING.value
    db.commit()
    return u


def revoke(db: Session, user_id: int) -> AssistantUser:
    """Back to waiting for approval, all permissions removed."""
    u = _user(db, user_id)
    u.role, u.approved_at = Role.PENDING.value, None
    u.permissions.clear()
    db.commit()
    return u


def set_categories(db: Session, user_id: int, categories: list[Category]) -> AssistantUser:
    u = _user(db, user_id)
    if u.role != Role.READ_ONLY.value and categories:
        raise Invalid("Approve the user before granting access")
    u.permissions.clear()
    db.flush()
    for c in dict.fromkeys(categories):
        u.permissions.append(UserPermission(category=Category(c).value))
    db.commit()
    return u
