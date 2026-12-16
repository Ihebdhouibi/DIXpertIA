"""Admin endpoints for public holidays and the working week (#254)."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.i18n import ApiError
from app.models.leaves import LeaveSettings, PublicHoliday
from app.models.user import User
from app.services.audit import record_event
from app.schemas.api import (
    LeaveSettingsOut,
    LeaveSettingsUpdate,
    PublicHolidayCreate,
    PublicHolidayOut,
)

router = APIRouter()


def _require_admin(current_user: User = Depends(get_current_user)) -> User:
    """Mirror of main.require_admin. Kept here because main.py imports this
    router, so importing back would be circular; a later refactor can move it
    into app/core/deps.py and both files import it from there."""
    if current_user.role != "admin":
        raise ApiError(403, "auth.admin_required")
    return current_user



@router.get("/public-holidays", response_model=list[PublicHolidayOut])
def list_public_holidays(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    year: Optional[int] = Query(None, ge=2000, le=2100),
):
    q = db.query(PublicHoliday)
    if year is not None:
        q = q.filter(
            PublicHoliday.day >= date(year, 1, 1),
            PublicHoliday.day <= date(year, 12, 31),
        )
    return [
        PublicHolidayOut(id=h.id, day=h.day, labelFr=h.label_fr, labelEn=h.label_en)
        for h in q.order_by(PublicHoliday.day).all()
    ]


@router.post("/public-holidays", status_code=201, response_model=PublicHolidayOut)
def create_public_holiday(
    body: PublicHolidayCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    if db.query(PublicHoliday).filter(PublicHoliday.day == body.day).first():
        raise ApiError(409, "holiday.exists")
    holiday = PublicHoliday(day=body.day, label_fr=body.labelFr, label_en=body.labelEn)
    db.add(holiday)
    db.flush()
    record_event(db, "public_holiday.created", "public_holiday", holiday.id,
                 after={"day": body.day.isoformat(),
                        "label_fr": body.labelFr, "label_en": body.labelEn})
    db.commit()
    db.refresh(holiday)
    return PublicHolidayOut(id=holiday.id, day=holiday.day,
                            labelFr=holiday.label_fr, labelEn=holiday.label_en)


@router.delete("/public-holidays/{holiday_id}", status_code=204)
def delete_public_holiday(
    holiday_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    holiday = db.query(PublicHoliday).filter(PublicHoliday.id == holiday_id).first()
    if holiday is None:
        raise ApiError(404, "holiday.not_found")
    before = {"day": holiday.day.isoformat(),
              "label_fr": holiday.label_fr, "label_en": holiday.label_en}
    db.delete(holiday)
    record_event(db, "public_holiday.deleted", "public_holiday", holiday_id,
                 before=before)
    db.commit()


@router.get("/leave-settings", response_model=LeaveSettingsOut)
def get_leave_settings(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(LeaveSettings).first()
    return LeaveSettingsOut(workingDays=row.working_days if row else "MON_FRI")


@router.put("/leave-settings", response_model=LeaveSettingsOut)
def update_leave_settings(
    body: LeaveSettingsUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(_require_admin),
):
    row = db.query(LeaveSettings).first()
    if row is None:
        row = LeaveSettings(id=True, working_days=body.workingDays)
        db.add(row)
        before = None
    else:
        before = {"working_days": row.working_days}
        row.working_days = body.workingDays
    record_event(db, "leave_settings.updated", "leave_settings", None,
                 before=before, after={"working_days": body.workingDays})
    db.commit()
    db.refresh(row)
    return LeaveSettingsOut(workingDays=row.working_days)
