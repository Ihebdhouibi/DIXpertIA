"""Carry-over rule (#254 part 2c)."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text


def _insert_carry(db, employee_id, year, days, valid_until):
    with db.begin() as c:
        c.execute(text(
            "INSERT INTO leave_movements "
            "(employee_id, year, type_conge, kind, days, effective_date, "
            "valid_until, reason) "
            "VALUES (:e, :y, 'PAYE', 'CARRY_OVER', :d, :ed, :vu, 'test')"),
            {"e": employee_id, "y": year, "d": days,
             "ed": date(year, 1, 1), "vu": valid_until})


def _bal(client, emp, year):
    r = client.get("/api/leaves/balances", headers=emp["headers"],
                   params={"year": year, "employee_id": emp["employee_id"]})
    assert r.status_code == 200, r.text
    return next(b for b in r.json()["balances"] if b["type"] == "paye")


@pytest.mark.identity("employee")
def test_first_read_of_new_year_closes_previous_and_records_carry_over(
    client, database, identities
):
    """Employee hired 2024, 21/year, took 16 days in 2025 → leftover 5.
    First read of 2026 closes 2025 and inserts CARRY_OVER (5 days,
    valid_until 31 March 2026)."""
    emp = identities["employee"]
    eid = emp["employee_id"]
    # Approve 16 days of leave in 2025
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_requests "
            "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
            "VALUES (:e, '2025-03-03', '2025-03-21', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
            {"e": eid})   # 15 working days in Mar 2025
        c.execute(text(
            "INSERT INTO leave_requests "
            "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
            "VALUES (:e, '2025-04-01', '2025-04-01', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
            {"e": eid})   # 1 more → 16 total
    _bal(client, emp, 2026)
    # Read the CARRY_OVER row for 2026
    with database.connect() as c:
        carried = c.execute(text(
            "SELECT days, valid_until FROM leave_movements "
            "WHERE employee_id = :e AND year = 2026 AND kind = 'CARRY_OVER'"),
            {"e": eid}).one()
    assert Decimal(carried.days) == Decimal(5)               # 21 − 16
    assert carried.valid_until == date(2026, 3, 31)


@pytest.mark.identity("employee")
def test_carry_over_is_capped_at_twelve(client, database, identities):
    """Leftover 21, cap 12 → CARRY_OVER days = 12."""
    emp = identities["employee"]
    eid = emp["employee_id"]
    # No requests in 2025 → leftover 21 → capped to 12
    _bal(client, emp, 2026)
    with database.connect() as c:
        carried = c.execute(text(
            "SELECT days FROM leave_movements "
            "WHERE employee_id = :e AND year = 2026 AND kind = 'CARRY_OVER'"),
            {"e": eid}).scalar()
    assert Decimal(carried) == Decimal(12)


@pytest.mark.identity("employee")
def test_closed_year_shows_zero_available_and_carried_days(
    client, database, identities
):
    """After closure, 2025 shows 0 available and the carried amount."""
    emp = identities["employee"]
    _bal(client, emp, 2026)   # triggers the close
    b = _bal(client, emp, 2025)
    assert b["availableDays"] == 0
    assert b["carriedDays"] is not None
    assert b["carriedDays"] > 0


@pytest.mark.identity("employee")
def test_reading_2026_twice_does_not_duplicate_the_carry_over_row(
    client, database, identities
):
    emp = identities["employee"]
    eid = emp["employee_id"]
    _bal(client, emp, 2026)
    _bal(client, emp, 2026)
    with database.connect() as c:
        n = c.execute(text(
            "SELECT count(*) FROM leave_movements "
            "WHERE employee_id = :e AND year = 2026 AND kind = 'CARRY_OVER'"),
            {"e": eid}).scalar()
    assert n == 1


@pytest.mark.identity("employee")
def test_expired_carry_over_is_not_counted(client, database, identities):
    """A CARRY_OVER past valid_until is excluded from the balance."""
    emp = identities["employee"]
    eid = emp["employee_id"]
    # Insert an expired carry-over (valid until 2024-03-31, today is 2026+)
    _insert_carry(database, eid, 2026, 5, date(2024, 3, 31))
    b = _bal(client, emp, 2026)
    # Entitlement is just the accrual (21) — expired carry-over 5 doesn't count
    assert b["entitlement"] == 21


@pytest.mark.identity("employee")
def test_valid_carry_over_is_counted(client, database, identities):
    """A CARRY_OVER with valid_until in the future adds to the entitlement."""
    emp = identities["employee"]
    eid = emp["employee_id"]
    _insert_carry(database, eid, 2026, 3, date(2099, 3, 31))
    b = _bal(client, emp, 2026)
    # 21 accrual + 3 carry-over = 24
    assert b["entitlement"] == 24
