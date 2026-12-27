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

from sqlalchemy import func, text
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert
from decimal import ROUND_HALF_UP

from app.models.employee import Employee
from app.models.leaves import LeaveMovement, LeaveRequest, LeaveStatus, LeaveType, LeaveSettings, PublicHoliday
from app.core.config import settings

WORKING_WEEKS = {"MON_FRI": frozenset(range(5)), "MON_SAT": frozenset(range(6))}


def _expiry_date(year: int) -> date:
    """Last day of `year`'s (M)-th month — CARRY_OVER for `year` expires then."""
    months = settings.LEAVE_CARRY_OVER_EXPIRY_MONTHS
    if months <= 0:
        return date(year, 1, 1)
    if months > 12:
        months = 12
    return date(year, months, monthrange(year, months)[1])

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
    """ADJUSTMENT + effective CARRY_OVER for the year.

    A CARRY_OVER row past `valid_until` still counts the days actually taken
    before expiry (FIFO — carry-over consumed first). Only the *unused*
    part expired; do not remove it from the balance, it just never was
    added.
    """
    today = date.today()

    adj = db.query(func.coalesce(func.sum(LeaveMovement.days), 0)).filter(
        LeaveMovement.employee_id == employee_id,
        LeaveMovement.year == year,
        LeaveMovement.type_conge == LeaveType.PAYE,
        LeaveMovement.kind == "ADJUSTMENT",
    ).scalar() or 0

    carry_rows = db.query(LeaveMovement).filter(
        LeaveMovement.employee_id == employee_id,
        LeaveMovement.year == year,
        LeaveMovement.type_conge == LeaveType.PAYE,
        LeaveMovement.kind == "CARRY_OVER",
    ).all()
    carry_total = Decimal(0)
    for row in carry_rows:
        if row.valid_until is None or row.valid_until >= today:
            carry_total += Decimal(row.days)
        else:
            used_before_expiry = _days_taken_up_to(db, employee_id, year, row.valid_until)
            carry_total += min(Decimal(row.days), used_before_expiry)

    return Decimal(adj) + carry_total


def _days_taken_up_to(db: Session, employee_id: int, year: int, cutoff: date) -> Decimal:
    """Approved paid-leave days in `year` up to and including `cutoff`."""
    holidays, week = settings_for(db, year)
    requests = db.query(LeaveRequest).filter(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.date_debut <= cutoff,
        LeaveRequest.date_fin >= date(year, 1, 1),
        LeaveRequest.statut == LeaveStatus.APPROUVE,
        LeaveRequest.type_conge == LeaveType.PAYE,
    ).all()
    total = Decimal(0)
    for r in requests:
        sub_start = max(r.date_debut, date(year, 1, 1))
        sub_end = min(r.date_fin, cutoff)
        if sub_end >= sub_start:
            total += leave_days(
                sub_start, sub_end, holidays, week,
                start_half=r.start_half and sub_start == r.date_debut,
                end_half=r.end_half and sub_end == r.date_fin,
            )
    return total

def _year_is_closed(db: Session, employee_id: int, year: int) -> bool:
    """A year is closed when a CARRY_OVER row for the following year exists."""
    return db.query(LeaveMovement.id).filter(
        LeaveMovement.employee_id == employee_id,
        LeaveMovement.year == year + 1,
        LeaveMovement.kind == "CARRY_OVER",
    ).first() is not None


def _carried_to_next_year(db: Session, employee_id: int, year: int) -> Decimal | None:
    """The CARRY_OVER amount for year+1 (what was carried out of `year`).

    None when the year is not closed; Decimal(0) when closed with nothing
    to carry (a zero-day row marks the closure).
    """
    row = db.query(func.sum(LeaveMovement.days)).filter(
        LeaveMovement.employee_id == employee_id,
        LeaveMovement.year == year + 1,
        LeaveMovement.type_conge == LeaveType.PAYE,
        LeaveMovement.kind == "CARRY_OVER",
    ).scalar()
    return Decimal(row) if row is not None else None


def expired_days(db: Session, employee: Employee, year: int) -> Decimal | None:
    """Days lost above the cap for a closed year; None for an open year.

    Computed at read time from the current annual_entitlement_days via
    entitlement(): if the rate changed after the year was closed, this
    reflects the current rate, while carriedDays stays frozen. Usually
    zero — the cap of 12 rarely bites.
    """
    carried = _carried_to_next_year(db, employee.id, year)
    if carried is None:
        return None
    approved = _approved_days(db, employee.id, year)
    total = entitlement(db, employee, year)
    return max(total - approved - carried, Decimal(0))


def _approved_days(db: Session, employee_id: int, year: int) -> Decimal:
    """Approved leave days for `year` — from leave_requests, as in balances()."""
    holidays, week = settings_for(db, year)
    requests = db.query(LeaveRequest).filter(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.date_debut <= date(year, 12, 31),
        LeaveRequest.date_fin >= date(year, 1, 1),
        LeaveRequest.statut == LeaveStatus.APPROUVE,
    ).all()

    return sum((days_in_year(r, year, holidays, week) for r in requests), Decimal(0))


def _close_year(db: Session, employee: Employee, year: int) -> None:
    """Record `year`'s leftover as a CARRY_OVER row for year+1."""
    if _year_is_closed(db, employee.id, year):
        return

    total = entitlement(db, employee, year)
    approved = _approved_days(db, employee.id, year)

    leftover = max(total - approved, Decimal(0))
    carried = min(leftover, Decimal(settings.LEAVE_CARRY_OVER_CAP_DAYS))
    db.execute(insert(LeaveMovement).values(
        employee_id=employee.id,
        year=year + 1,
        type_conge=LeaveType.PAYE,
        kind="CARRY_OVER",
        days=carried,
        effective_date=date(year + 1, 1, 1),
        valid_until=_expiry_date(year + 1),
        reason=f"year-end carry-over from {year}",
    ).on_conflict_do_nothing(
        index_elements=["employee_id", "year", "type_conge"],
        index_where=text("kind = 'CARRY_OVER'"),
    ))
    db.flush()


def _has_pending_paid_leave(db: Session, employee_id: int, year: int) -> bool:
    """True when a paid-leave request touching `year` still awaits a decision."""
    return db.query(LeaveRequest.id).filter(
        LeaveRequest.employee_id == employee_id,
        LeaveRequest.date_debut <= date(year, 12, 31),
        LeaveRequest.date_fin >= date(year, 1, 1),
        LeaveRequest.type_conge == LeaveType.PAYE,
        LeaveRequest.statut == LeaveStatus.EN_ATTENTE,
    ).first() is not None


def _close_all_past_years(db: Session, employee: Employee) -> None:
    """Close every year strictly before today — lazy, no scheduled job.

    A year with a paid-leave request still pending is left open, so the
    request can still be approved (approval is refused once its year is
    closed). The loop stops there: a later year cannot be closed before the
    carry-over coming into it is known. The first read after the last
    decision closes the year with the approved days counted.
    """
    today_year = date.today().year
    for y in range(employee.hired_on.year, today_year):
        if _year_is_closed(db, employee.id, y):
            continue
        if _has_pending_paid_leave(db, employee.id, y):
            return
        _close_year(db, employee, y)


def balances(db: Session, employee: Employee, year: int) -> list[dict]:
    _close_all_past_years(db, employee)

    first, last = date(year, 1, 1), date(year, 12, 31)
    holidays, week = settings_for(db, year)
    requests = db.query(LeaveRequest).filter(
        LeaveRequest.employee_id == employee.id,
        LeaveRequest.date_debut <= last,
        LeaveRequest.date_fin >= first,
        LeaveRequest.statut.in_([LeaveStatus.APPROUVE, LeaveStatus.EN_ATTENTE]),
    ).all()


    out = {kind: {"type": kind.value, "entitlement": 0.0, "approvedDays": 0.0,
                  "pendingDays": 0.0, "availableDays": 0.0, "carriedDays": None, "expiredDays": None}
           for kind in LeaveType}

    # Non-paid leave types — count from requests, same as before
    for request in requests:
        if request.type_conge == LeaveType.PAYE:
            continue
        key = "approvedDays" if request.statut == LeaveStatus.APPROUVE else "pendingDays"
        out[request.type_conge][key] += float(days_in_year(request, year, holidays, week))

    paid = out[LeaveType.PAYE]
    carried_out = _carried_to_next_year(db, employee.id, year)

    if carried_out is not None:
        # Closed year: everything that was left moved out as CARRY_OVER.
        approved = _approved_days(db, employee.id, year)
        expired = expired_days(db, employee, year)
        paid["entitlement"] = float(approved + carried_out + expired)   # derived: what the year had
        paid["approvedDays"] = float(approved)
        paid["pendingDays"] = 0.0
        paid["availableDays"] = 0.0
        paid["carriedDays"] = float(carried_out)
        paid["expiredDays"] = float(expired)
    else:
        approved, pending = Decimal(0), Decimal(0)
        for request in requests:
            if request.type_conge != LeaveType.PAYE:
                continue
            d = days_in_year(request, year, holidays, week)
            if request.statut == LeaveStatus.APPROUVE:
                approved += d
            else:
                pending += d
        paid["entitlement"] = float(entitlement(db, employee, year))
        paid["approvedDays"] = float(approved)
        paid["pendingDays"] = float(pending)
        paid["availableDays"] = paid["entitlement"] - paid["approvedDays"]
        paid["carriedDays"] = None
        paid["expiredDays"] = None
    db.commit()

    return list(out.values())
