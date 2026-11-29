from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db.session import get_db
from fastapi import HTTPException

from app.services.analytics import TimeBreakdown, WeekReport, time_breakdown, week_report
from app.services.dashboard import TodaySummary, today_summary

router = APIRouter(tags=["dashboard"])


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
