from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services import dashboard_data
from app.services import focus as focus_svc
from app.services import insights as insights_svc
from app.services import productivity as productivity_svc
from app.services.analytics import TimeBreakdown, WeekReport, time_breakdown, week_report
from app.services.common import local_today, user_tz
from app.services.dashboard import TodaySummary, today_summary

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=dashboard_data.DashboardData)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    """Everything the Dashboard shows, in one request. Never includes academic information."""
    await request.app.state.gsync.ensure_fresh()
    return dashboard_data.build(db)


@router.post("/dashboard/insights/refresh", response_model=insights_svc.InsightSet)
async def refresh_insights(request: Request, db: Session = Depends(get_db)):
    """Ask the local AI for fresh insights now (falls back to the rule-based ones, with a note, if it can't)."""
    return insights_svc.with_ui(db, await insights_svc.refresh(request.app.state, db))


@router.get("/dashboard/productivity", response_model=productivity_svc.Productivity)
async def dashboard_productivity(request: Request, days: int = 7, db: Session = Depends(get_db)):
    """Focus, tasks, time allocation and the next 7 days' workload over the last 7, 30 or 90 days."""
    if days not in productivity_svc.RANGES:
        raise HTTPException(422, "days must be 7, 30 or 90")
    await request.app.state.gsync.ensure_fresh()
    return productivity_svc.report(db, days)


@router.get("/dashboard/time", response_model=TimeBreakdown)
async def dashboard_time(request: Request, period: str = "today", db: Session = Depends(get_db)):
    """Where your time goes, for the Dashboard: classes and Canvas items count only as anonymous "Busy" time."""
    if period not in ("today", "week"):
        raise HTTPException(422, "period must be today or week")
    await request.app.state.gsync.ensure_fresh()
    return time_breakdown(db, period, hide_academic=True)


@router.get("/dashboard/focus", response_model=focus_svc.FocusHistory)
def dashboard_focus(days: int = 7, db: Session = Depends(get_db)):
    """Real focus time per day (task-timer stretches + recorded habit sessions) for the last `days` days."""
    if not 1 <= days <= 366:
        raise HTTPException(422, "days must be 1..366")
    end = local_today(user_tz(db))
    return focus_svc.days(db, end - timedelta(days=days - 1), end)


@router.get("/dashboard/history", response_model=list[focus_svc.Snapshot])
def dashboard_history(days: int = 30, db: Session = Depends(get_db)):
    """Frozen numbers for finished days (only days since history tracking started)."""
    if not 1 <= days <= 366:
        raise HTTPException(422, "days must be 1..366")
    focus_svc.snapshot_missing(db)
    end = local_today(user_tz(db)) - timedelta(days=1)
    return focus_svc.snapshots(db, end - timedelta(days=days - 1), end)


@router.get("/dashboard/today", response_model=TodaySummary)
async def today(request: Request, db: Session = Depends(get_db)):
    await request.app.state.gsync.ensure_fresh()
    return today_summary(db)


@router.get("/analytics/week", response_model=WeekReport)
def week(offset: int = 0, db: Session = Depends(get_db)):
    """This week's numbers (offset=1 for last week)."""
    if not 0 <= offset <= 52:
        raise HTTPException(422, "offset must be 0..52")
    return week_report(db, offset)


@router.get("/analytics/time", response_model=TimeBreakdown)
async def time(request: Request, period: str = "today", db: Session = Depends(get_db)):
    """Where your time goes today or this week: by event, classes, other events and free time."""
    if period not in ("today", "week"):
        raise HTTPException(422, "period must be today or week")
    await request.app.state.gsync.ensure_fresh()
    return time_breakdown(db, period)
