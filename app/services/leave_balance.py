"""Leave balances (#121): entitlement minus approved days, pending days apart.

The rules of this first version, written on #121:
- a leave day is a working day, Monday to Friday; weekends are not counted;
- public holidays (a table kept by the admin) and half days are handled here
  (#254 part 1); carry-over and proration come next;
- only paid leave (`paye`) has an entitlement. Sick and unpaid leave are
  counted, not capped;
- a request spanning two years counts in each year for its days in it.
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.employee import Employee
from app.models.leaves import LeaveEntitlement, LeaveRequest, LeaveStatus, LeaveType, LeaveSettings, PublicHoliday


WORKING_WEEKS = {"MON_FRI": frozenset(range(5)), "MON_SAT": frozenset(range(6))}


def leave_days(
    start: date,
    end: date,
    holidays: frozenset = frozenset(),
    week: str = "MON_FRI",
    start_half: bool = False,
    end_half: bool = False,
) -> Decimal:
    """Working days from `start` to `end`, both included, minus public holidays.

    A half day counts 0.5. A holiday or a non-working day is never counted,
    so a half day that falls on one removes nothing.
    """
    if end < start:
        return Decimal(0)
    working = WORKING_WEEKS[week]

    def counts(d):
        return d.weekday() in working and d not in holidays

    total = Decimal(sum(1 for i in range((end - start).days + 1)
                        if counts(start + timedelta(days=i))))
    if start_half and counts(start):
        total -= Decimal("0.5")
    if end_half and counts(end) and not (start == end and start_half):
        total -= Decimal("0.5")
    return total


def days_in_year(
    request: LeaveRequest, year: int, holidays: frozenset, week: str
) -> Decimal:
    """The days of a request that fall in `year`. A half day is kept only in
    the year that holds the day it belongs to."""
    first, last = date(year, 1, 1), date(year, 12, 31)
    start = max(request.date_debut, first)
    end = min(request.date_fin, last)
    return leave_days(
        start, end, holidays, week,
        start_half=request.start_half and start == request.date_debut,
        end_half=request.end_half and end == request.date_fin,
    )


def settings_for(db: Session, year: int) -> tuple[frozenset, str]:
    """The public holidays of `year` and the working week."""
    days = {
        h for (h,) in db.query(PublicHoliday.day).filter(
            PublicHoliday.day >= date(year, 1, 1),
            PublicHoliday.day <= date(year, 12, 31),
        )
    }
    week = db.query(LeaveSettings.working_days).scalar() or "MON_FRI"
    return frozenset(days), week


def request_duration(db: Session, request: LeaveRequest) -> float:
    """The total working days of a request across its years, holidays included.

    The list view uses this; the balance splits the same figure per year.
    """
    total = Decimal(0)
    for year in range(request.date_debut.year, request.date_fin.year + 1):
        holidays, week = settings_for(db, year)
        total += days_in_year(request, year, holidays, week)
    return float(total)

def request_durations(db: Session, requests: list[LeaveRequest]) -> dict[int, float]:
    """The total working days of each request, holidays and half days included.

    The list view uses this; the balance splits the same figures per year.
    Holidays and the working week are queried once per distinct year.
    """
    years = {y for r in requests
             for y in range(r.date_debut.year, r.date_fin.year + 1)}
    settings = {y: settings_for(db, y) for y in years}
    out: dict[int, float] = {}
    for r in requests:
        total = Decimal(0)
        for y in range(r.date_debut.year, r.date_fin.year + 1):
            hols, week = settings[y]
            total += days_in_year(r, y, hols, week)
        out[r.id] = float(total)
    return out

def entitlement(db: Session, employee: Employee, year: int) -> Decimal:
    """The paid leave of `employee` for `year`.

    A year already recorded keeps its figure. The current or a past year not
    recorded yet is recorded now, from `annual_entitlement_days`, so a later
    change of that figure never rewrites it. A future year is not recorded:
    it shows today's figure until it starts. Before the year of hire: none.
    """
    if year < employee.hired_on.year:
        return Decimal(0)
    row = _recorded(db, employee.id, year)
    if row is not None:
        return row.days
    days = Decimal(employee.annual_entitlement_days)
    if year > date.today().year:
        return days
    # ON CONFLICT: two first reads at once both try to record the year.
    db.execute(insert(LeaveEntitlement).values(
        employee_id=employee.id, year=year, type_conge=LeaveType.PAYE, days=days,
    ).on_conflict_do_nothing(constraint="uq_employee_year_type"))
    db.commit()
    return _recorded(db, employee.id, year).days


def _recorded(db: Session, employee_id: int, year: int) -> LeaveEntitlement | None:
    return db.query(LeaveEntitlement).filter(
        LeaveEntitlement.employee_id == employee_id,
        LeaveEntitlement.year == year,
        LeaveEntitlement.type_conge == LeaveType.PAYE,
    ).first()


def balances(db: Session, employee: Employee, year: int) -> list[dict]:
    """One balance per leave type, in LeaveType order."""
    first, last = date(year, 1, 1), date(year, 12, 31)
    holidays, week = settings_for(db, year)
    requests = db.query(LeaveRequest).filter(
        LeaveRequest.employee_id == employee.id,
        LeaveRequest.date_debut <= last,
        LeaveRequest.date_fin >= first,
        LeaveRequest.statut.in_([LeaveStatus.APPROUVE, LeaveStatus.EN_ATTENTE]),
    ).all()
    out = {kind: {"type": kind.value, "entitlement": 0.0, "approvedDays": 0.0,
                  "pendingDays": 0.0, "availableDays": 0.0} for kind in LeaveType}
    for request in requests:
        key = "approvedDays" if request.statut == LeaveStatus.APPROUVE else "pendingDays"
        out[request.type_conge][key] += float(days_in_year(request, year, holidays, week))

    paid = out[LeaveType.PAYE]
    paid["entitlement"] = float(entitlement(db, employee, year))
    paid["availableDays"] = paid["entitlement"] - paid["approvedDays"]
    return list(out.values())
