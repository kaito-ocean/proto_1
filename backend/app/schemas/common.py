from datetime import datetime, timezone

from pydantic import AfterValidator
from typing import Annotated


def _require_tz(v: datetime | None) -> datetime | None:
    if v is not None and v.tzinfo is None:
        raise ValueError("datetime must include a timezone offset, e.g. 2026-11-27T10:00:00-05:00")
    return v.astimezone(timezone.utc) if v else v


AwareDatetime = Annotated[datetime, AfterValidator(_require_tz)]
