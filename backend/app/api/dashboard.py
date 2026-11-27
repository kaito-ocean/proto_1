from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db.session import get_db
from fastapi import HTTPException

from app.services.analytics import WeekReport, week_report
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
