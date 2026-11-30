from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.db.models import Habit
from app.db.session import get_db
from app.schemas.habits import (ActiveSession, DayCompletion, GoalCreate, GoalOut, GoalUpdate, HabitCreate, HabitLogIn,
                                HabitLogOut, HabitOut, HabitSessionOut, HabitUpdate, SessionDay, SessionRecord)
from app.services import habit_sessions as sessions
from app.services import habits as svc
from app.services import settings as settings_svc
from app.services.common import get_or_404, local_today, user_tz

router = APIRouter(tags=["habits"])


def _with_stats(db: Session, habit: Habit, today: date, week_start: str) -> HabitOut:
    logs = svc.logs_between(db, habit.id, today - timedelta(days=400), today)
    out = HabitOut.model_validate(habit)
    out.stats = svc.compute_stats(habit, logs, today, week_start)
    out.session_stats = sessions.stats(db, habit.id, user_tz(db), today, week_start)
    return out


@router.get("/habits", response_model=list[HabitOut])
def list_habits(include_inactive: bool = False, db: Session = Depends(get_db)):
    today = local_today(user_tz(db))
    ws = settings_svc.get_general(db).week_start
    return [_with_stats(db, h, today, ws) for h in svc.list_habits(db, include_inactive)]


@router.post("/habits", response_model=HabitOut, status_code=201)
def create_habit(data: HabitCreate, db: Session = Depends(get_db)):
    return svc.create_habit(db, data)


@router.get("/habits/completion", response_model=list[DayCompletion])
def completion(days: int = 30, db: Session = Depends(get_db)):
    if not 1 <= days <= 366:
        raise HTTPException(422, "days must be 1..366")
    today = local_today(user_tz(db))
    return svc.daily_completion(db, today - timedelta(days=days - 1), today)


@router.get("/habits/{habit_id}", response_model=HabitOut)
def get_habit(habit_id: int, db: Session = Depends(get_db)):
    return _with_stats(db, get_or_404(db, Habit, habit_id), local_today(user_tz(db)),
                       settings_svc.get_general(db).week_start)


@router.patch("/habits/{habit_id}", response_model=HabitOut)
def update_habit(habit_id: int, data: HabitUpdate, db: Session = Depends(get_db)):
    return svc.update_habit(db, habit_id, data)


@router.delete("/habits/{habit_id}", status_code=204)
def delete_habit(habit_id: int, db: Session = Depends(get_db)):
    svc.delete_habit(db, habit_id)
    return Response(status_code=204)


@router.get("/habits/{habit_id}/logs", response_model=list[HabitLogOut])
def list_logs(habit_id: int, start: date | None = None, end: date | None = None, db: Session = Depends(get_db)):
    habit = get_or_404(db, Habit, habit_id)
    end = end or local_today(user_tz(db))
    start = start or end - timedelta(days=90)
    return [HabitLogOut(day=l.day, value=l.value, note=l.note, done=svc.is_done(habit, l))
            for l in svc.logs_between(db, habit_id, start, end)]


@router.put("/habits/{habit_id}/logs/{day}", response_model=HabitLogOut)
def log_day(habit_id: int, day: date, data: HabitLogIn, db: Session = Depends(get_db)):
    if day > local_today(user_tz(db)):
        raise HTTPException(422, "Can't log a habit for a future day")
    log = svc.log_day(db, habit_id, day, data)
    habit = get_or_404(db, Habit, habit_id)
    return HabitLogOut(day=log.day, value=log.value, note=log.note, done=svc.is_done(habit, log))


@router.delete("/habits/{habit_id}/logs/{day}", status_code=204)
def unlog_day(habit_id: int, day: date, db: Session = Depends(get_db)):
    svc.unlog_day(db, habit_id, day)
    return Response(status_code=204)


# ---- timed sessions ----

@router.get("/habit-sessions/active", response_model=ActiveSession)
def active_session(db: Session = Depends(get_db)):
    s = sessions.active(db)
    return ActiveSession(session=sessions.out(s) if s else None)


@router.post("/habits/{habit_id}/sessions", response_model=HabitSessionOut, status_code=201)
def start_session(habit_id: int, db: Session = Depends(get_db)):
    """Start a timer for this habit (or return its running one). 409 if another habit's session is open."""
    try:
        return sessions.out(sessions.start(db, habit_id))
    except sessions.SessionConflict as e:
        raise HTTPException(409, str(e))


@router.post("/habit-sessions/{session_id}/{action}", response_model=HabitSessionOut)
def session_action(session_id: int, action: Literal["pause", "resume", "stop"], db: Session = Depends(get_db)):
    fn = {"pause": sessions.pause, "resume": sessions.resume, "stop": sessions.stop}[action]
    return sessions.out(fn(db, session_id))


@router.put("/habit-sessions/{session_id}", response_model=HabitSessionOut)
def record_session(session_id: int, data: SessionRecord, db: Session = Depends(get_db)):
    """Record a stopped session, or edit a recorded one."""
    tz = user_tz(db)
    return sessions.out(sessions.record(db, session_id, data, tz, local_today(tz)))


@router.delete("/habit-sessions/{session_id}", status_code=204)
def discard_session(session_id: int, db: Session = Depends(get_db)):
    sessions.discard(db, session_id)
    return Response(status_code=204)


@router.get("/habits/{habit_id}/sessions", response_model=list[HabitSessionOut])
def session_log(habit_id: int, limit: int = 50, before_id: int | None = None, db: Session = Depends(get_db)):
    """Recorded sessions, newest first. Page with before_id (the last id you have)."""
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be 1..500")
    return [sessions.out(s) for s in sessions.history(db, habit_id, limit, before_id)]


@router.get("/habits/{habit_id}/sessions/daily", response_model=list[SessionDay])
def session_daily(habit_id: int, days: int = 30, db: Session = Depends(get_db)):
    if not 1 <= days <= 366:
        raise HTTPException(422, "days must be 1..366")
    tz = user_tz(db)
    today = local_today(tz)
    return sessions.daily(db, habit_id, tz, today - timedelta(days=days - 1), today)


# ---- goals ----

@router.get("/goals", response_model=list[GoalOut])
def list_goals(db: Session = Depends(get_db)):
    return svc.list_goals(db)


@router.post("/goals", response_model=GoalOut, status_code=201)
def create_goal(data: GoalCreate, db: Session = Depends(get_db)):
    return svc.create_goal(db, data)


@router.patch("/goals/{goal_id}", response_model=GoalOut)
def update_goal(goal_id: int, data: GoalUpdate, db: Session = Depends(get_db)):
    return svc.update_goal(db, goal_id, data)


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, db: Session = Depends(get_db)):
    svc.delete_goal(db, goal_id)
    return Response(status_code=204)
