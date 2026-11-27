from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.db.models import Habit
from app.db.session import get_db
from app.schemas.habits import (DayCompletion, GoalCreate, GoalOut, GoalUpdate, HabitCreate, HabitLogIn, HabitLogOut,
                                HabitOut, HabitUpdate)
from app.services import habits as svc
from app.services import settings as settings_svc
from app.services.common import get_or_404, local_today, user_tz

router = APIRouter(tags=["habits"])


def _with_stats(db: Session, habit: Habit, today: date, week_start: str) -> HabitOut:
    logs = svc.logs_between(db, habit.id, today - timedelta(days=400), today)
    out = HabitOut.model_validate(habit)
    out.stats = svc.compute_stats(habit, logs, today, week_start)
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
