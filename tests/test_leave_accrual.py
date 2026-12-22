"""Leave accrual formula (#254 part 2b)."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="module")
def lb():
    from app.services import leave_balance
    return leave_balance


def _emp(hired, left=None, days=21):
    return SimpleNamespace(hired_on=hired, left_on=left, annual_entitlement_days=days)


# --- months_worked() -------------------------------------------------------------

def test_full_year_is_twelve_months(lb):
    assert lb.months_worked(_emp(date(2024, 1, 1)), 2026) == 12


def test_hired_mid_march_counts_half(lb):
    # Present 15 Mar -> 31 Dec: Mar half (17 days), Apr-Dec full = 9.5
    assert lb.months_worked(_emp(date(2026, 3, 15)), 2026) == Decimal("9.5")


def test_hired_late_march_skips_march(lb):
    # Present 20 Mar -> 31 Dec: Mar has 12 days (<15) -> 9 months
    assert lb.months_worked(_emp(date(2026, 3, 20)), 2026) == 9


def test_left_mid_september_counts_half(lb):
    assert lb.months_worked(_emp(date(2024, 1, 1), left=date(2026, 9, 15)), 2026) == Decimal("8.5")


def test_left_before_hire_is_zero(lb):
    assert lb.months_worked(_emp(date(2026, 6, 1), left=date(2026, 3, 1)), 2026) == 0


def test_year_before_hire_is_zero(lb):
    assert lb.months_worked(_emp(date(2027, 1, 1)), 2026) == 0


def test_year_after_leaving_is_zero(lb):
    assert lb.months_worked(_emp(date(2024, 1, 1), left=date(2025, 12, 31)), 2026) == 0


# --- entitlement() at read time --------------------------------------------------

def test_accrual_uses_annual_rate(lb, database, identities):
    """Full year, 21 days/year -> 21. Rate 30 -> 30."""
    from app.models.employee import Employee
    from sqlalchemy.orm import Session

    emp = identities["employee"]
    db = Session(bind=database)
    try:
        e = db.query(Employee).filter(Employee.id == emp["employee_id"]).first()
        e.hired_on = date(2026, 1, 1)
        e.left_on = None
        e.annual_entitlement_days = 30
        db.commit()
        assert lb.entitlement(db, e, 2026) == 30
    finally:
        e.hired_on = date(2024, 1, 1)
        e.annual_entitlement_days = 21
        db.commit()
        db.close()


def test_prorated_year_uses_months_worked(lb, database, identities):
    """Hired Jul 1, rate 21 -> 6 months -> 10.5."""
    from app.models.employee import Employee
    from sqlalchemy.orm import Session

    emp = identities["employee"]
    db = Session(bind=database)
    try:
        e = db.query(Employee).filter(Employee.id == emp["employee_id"]).first()
        e.hired_on = date(2026, 7, 1)
        e.left_on = None
        e.annual_entitlement_days = 21
        db.commit()
        assert lb.entitlement(db, e, 2026) == Decimal("10.5")
    finally:
        e.hired_on = date(2024, 1, 1)
        db.commit()
        db.close()

def test_partial_year_rounds_to_two_decimals(lb, database, identities):
    """9.5 x 21 / 12 = 16.625 -> 16.63 (ROUND_HALF_UP)."""
    from app.models.employee import Employee
    from sqlalchemy.orm import Session

    emp = identities["employee"]
    db = Session(bind=database)
    try:
        e = db.query(Employee).filter(Employee.id == emp["employee_id"]).first()
        e.hired_on = date(2026, 3, 15)
        e.left_on = None
        e.annual_entitlement_days = 21
        db.commit()
        assert lb.entitlement(db, e, 2026) == Decimal("16.63")
    finally:
        e.hired_on = date(2024, 1, 1)
        db.commit()
        db.close()
