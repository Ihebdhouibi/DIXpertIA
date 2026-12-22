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
from calendar import monthrange

from sqlalchemy import func
from sqlalchemy.orm import Session
from decimal import ROUND_HALF_UP

from app.models.employee import Employee
from app.models.leaves import LeaveMovement, LeaveRequest, LeaveStatus, LeaveType, LeaveSettings, PublicHoliday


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


def months_worked(employee: Employee, year: int) -> Decimal:
    """Months the employee worked in `year`, as a Decimal.

    0.5 if present >= 15 days of the month, 1 if the whole month,
    0 for a year entirely before hire or after leaving.
    """
    start = max(date(year, 1, 1), employee.hired_on)
    end = min(date(year, 12, 31), employee.left_on or date(year, 12, 31))
    if end < start:
        return Decimal(0)

    total = Decimal(0)
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        last = monthrange(y, m)[1]
        first_day = start.day if (y, m) == (start.year, start.month) else 1
        last_day = end.day if (y, m) == (end.year, end.month) else last
        present = last_day - first_day + 1
        if present >= last:
            total += 1
        elif present >= 15:
            total += Decimal("0.5")
        m += 1
        if m > 12:
            m = 1
            y += 1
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
    """Paid leave for `year`, design (a) from #254.

    A stored ACCRUAL (from #121's migration or an admin correction) is
    frozen and used. Every other year computes at read time:
    months_worked x annual_entitlement_days / 12. No auto-insert.

    The accrual covers the whole year — hire -> 31 Dec, or -> left_on —
    not only the months up to today. An employee hired on 1 Jan with a
    21-day contract accrues 21 days on 1 Jan, not gradually through the
    year. Same figures as #121, and it lets employees plan leave ahead.

    Rounded to 2 decimals (ROUND_HALF_UP, matching numeric(5, 2)):
    9.5 x 21 / 12 = 16.625 -> 16.63.
    """
    if year < employee.hired_on.year:
        return Decimal(0)

    accrual = _recorded_accrual(db, employee.id, year)
    if accrual is None:
        accrual = (months_worked(employee, year)
                   * Decimal(employee.annual_entitlement_days) / Decimal(12))

    others = _ledger_sum_non_accrual(db, employee.id, year)
    return (accrual + others).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _recorded_accrual(db: Session, employee_id: int, year: int) -> Decimal | None:
    """The year's stored ACCRUAL, if any (frozen value)."""
    row = db.query(func.sum(LeaveMovement.days)).filter(
        LeaveMovement.employee_id == employee_id,
        LeaveMovement.year == year,
        LeaveMovement.type_conge == LeaveType.PAYE,
        LeaveMovement.kind == "ACCRUAL",
    ).scalar()
    return Decimal(row) if row else None


def _ledger_sum_non_accrual(db: Session, employee_id: int, year: int) -> Decimal:
    """ADJUSTMENT + CARRY_OVER for the year — added on top of the accrual."""
    row = db.query(func.coalesce(func.sum(LeaveMovement.days), 0)).filter(
        LeaveMovement.employee_id == employee_id,
        LeaveMovement.year == year,
        LeaveMovement.type_conge == LeaveType.PAYE,
        LeaveMovement.kind != "ACCRUAL",
    ).scalar() or 0
    return Decimal(row)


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
