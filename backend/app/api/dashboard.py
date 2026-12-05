from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db.session import get_db
from fastapi import HTTPException

from app.services.analytics import TimeBreakdown, WeekReport, time_breakdown, week_report
from app.services import dashboard_data
from app.services.dashboard import TodaySummary, today_summary

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=dashboard_data.DashboardData)
async def dashboard(request: Request, db: Session = Depends(get_db)):
    """Everything the Dashboard shows, in one request. Never includes academic information."""
    await request.app.state.gsync.ensure_fresh()
    return dashboard_data.build(db)


@router.get("/dashboard/time", response_model=TimeBreakdown)
async def dashboard_time(request: Request, period: str = "today", db: Session = Depends(get_db)):
    """Where your time goes, for the Dashboard: classes and Canvas items count only as anonymous "Busy" time."""
    if period not in ("today", "week"):
        raise HTTPException(422, "period must be today or week")
    await request.app.state.gsync.ensure_fresh()
    return time_breakdown(db, period, hide_academic=True)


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
