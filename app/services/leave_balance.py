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

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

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

def _has_accrual(db: Session, employee_id: int, year: int) -> bool:
    return db.query(LeaveMovement.id).filter(
        LeaveMovement.employee_id == employee_id,
        LeaveMovement.year == year,
        LeaveMovement.type_conge == LeaveType.PAYE,
        LeaveMovement.kind == "ACCRUAL",
    ).first() is not None


def entitlement(db: Session, employee: Employee, year: int) -> Decimal:
    """The paid leave of `employee` for `year`, from the ledger.

    A year already recorded keeps its figure: the sum of its movements.
    The current or a past year not recorded yet is recorded now, as one ACCRUAL
    from `annual_entitlement_days` (2b will switch to read-time accrual; the
    ledger shape is unchanged). A future year is not recorded: it shows
    annual_entitlement_days plus any non-ACCRUAL movement already on it, so
    an admin ADJUSTMENT on a future year is not lost. Before hire: zero.
    """
    if year < employee.hired_on.year:
        return Decimal(0)

    if year > date.today().year:
        # Future year: virtual ACCRUAL (not recorded), plus whatever real
        # movements (CARRY_OVER, ADJUSTMENT) already exist for it.
        total = _ledger_sum(db, employee.id, year)
        if not _has_accrual(db, employee.id, year):
            total += Decimal(employee.annual_entitlement_days)
        return total

    if not _has_accrual(db, employee.id, year):
        # First read of a past/current year: record the year's ACCRUAL.
        db.execute(insert(LeaveMovement).values(
            employee_id=employee.id, year=year, type_conge=LeaveType.PAYE,
            kind="ACCRUAL", days=Decimal(employee.annual_entitlement_days),
            effective_date=date(year, 1, 1),
            reason="auto-recorded from annual_entitlement_days",
        ).on_conflict_do_nothing(
            index_elements=["employee_id", "year", "type_conge"],
            index_where=text("kind = 'ACCRUAL'"),
        ))
        db.commit()
    return _ledger_sum(db, employee.id, year)

def _ledger_sum(db: Session, employee_id: int, year: int) -> Decimal:
    return Decimal(
        db.query(func.coalesce(func.sum(LeaveMovement.days), 0)).filter(
            LeaveMovement.employee_id == employee_id,
            LeaveMovement.year == year,
            LeaveMovement.type_conge == LeaveType.PAYE,
        ).scalar() or 0
    )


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
