from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.dashboard import TodaySummary, today_summary

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard/today", response_model=TodaySummary)
def today(db: Session = Depends(get_db)):
    return today_summary(db)
