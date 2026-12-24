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
    """Employee hired 2025-01-01, 21/year, took 16 days in 2025 → leftover 5.
    First read of 2026 closes 2025 and inserts CARRY_OVER (5 days,
    valid_until 31 March 2026)."""
    emp = identities["employee"]
    eid = emp["employee_id"]

    # Hire in 2025 so 2024 does not accrue — no prior-year carry cascades in.
    # (Without this, 2024 closes and carries 12 into 2025, which the cap then
    # recomputes to 12; the narrative here is specifically 21 - 16 = 5.)
    with database.begin() as c:
        c.execute(text("UPDATE employees SET hired_on = '2025-01-01' WHERE id = :e"),
                  {"e": eid})
    try:
        with database.begin() as c:
            # 15 working days in March 2025 + 1 in April = 16 total
            c.execute(text(
                "INSERT INTO leave_requests "
                "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
                "VALUES (:e, '2025-03-03', '2025-03-21', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
                {"e": eid})
            c.execute(text(
                "INSERT INTO leave_requests "
                "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
                "VALUES (:e, '2025-04-01', '2025-04-01', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
                {"e": eid})
        _bal(client, emp, 2026)
        with database.connect() as c:
            carried = c.execute(text(
                "SELECT days, valid_until FROM leave_movements "
                "WHERE employee_id = :e AND year = 2026 AND kind = 'CARRY_OVER'"),
                {"e": eid}).one()
        assert Decimal(carried.days) == Decimal(5)
        assert carried.valid_until == date(2026, 3, 31)
    finally:
        with database.begin() as c:
            c.execute(text("UPDATE employees SET hired_on = '2024-01-01' WHERE id = :e"),
                      {"e": eid})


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


@pytest.mark.identity("employee")
def test_expired_carry_over_that_was_used_still_counts(client, database, identities):
    """The bug the review caught: 21 accrued + 5 carried, all 5 taken in
    February. From 1 April the carry-over row is past valid_until, but the
    5 February days must still count — the balance stays 21, not 16."""
    emp = identities["employee"]
    eid = emp["employee_id"]
    _insert_carry(database, eid, 2026, 5, date(2026, 3, 31))
    with database.begin() as c:
        # 5 approved working days in February 2026
        c.execute(text(
            "INSERT INTO leave_requests "
            "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
            "VALUES (:e, '2026-02-02', '2026-02-06', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
            {"e": eid})
    b = _bal(client, emp, 2026)
    # 21 accrual + 5 effective carry-over (all 5 used before expiry) − 5 approved = 21
    assert b["entitlement"] == 26     # entitlement: accrual + effective_carry
    assert b["availableDays"] == 21


@pytest.mark.identity("employee")
def test_expired_carry_over_only_unused_part_expires(client, database, identities):
    """3 days used before expiry, 2 taken after: only the 2 unused expire."""
    emp = identities["employee"]
    eid = emp["employee_id"]
    _insert_carry(database, eid, 2026, 5, date(2026, 3, 31))
    with database.begin() as c:
        # 3 days in March (before expiry)
        c.execute(text(
            "INSERT INTO leave_requests "
            "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
            "VALUES (:e, '2026-03-02', '2026-03-04', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
            {"e": eid})
        # 2 days in May (after expiry)
        c.execute(text(
            "INSERT INTO leave_requests "
            "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
            "VALUES (:e, '2026-05-04', '2026-05-05', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
            {"e": eid})
    b = _bal(client, emp, 2026)
    # effective carry = min(5, 3) = 3; entitlement = 21 + 3 = 24
    # 5 days taken total → available = 24 - 5 = 19
    assert b["entitlement"] == 24
    assert b["availableDays"] == 19


def test_duplicate_carry_over_is_refused_by_the_unique_index(database, identities):
    """The partial unique index uq_leave_movements_carry_over makes a second
    CARRY_OVER for the same (employee, year, type) fail — that's what lets
    _close_year use ON CONFLICT DO NOTHING safely."""
    from sqlalchemy.exc import DBAPIError
    emp = identities["employee"]
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_movements "
            "(employee_id, year, type_conge, kind, days, effective_date, "
            "valid_until, reason) "
            "VALUES (:e, 2026, 'PAYE', 'CARRY_OVER', 5, '2026-01-01', "
            "'2026-03-31', 'first')"),
            {"e": emp["employee_id"]})
    with pytest.raises(DBAPIError):
        with database.begin() as c:
            c.execute(text(
                "INSERT INTO leave_movements "
                "(employee_id, year, type_conge, kind, days, effective_date, "
                "valid_until, reason) "
                "VALUES (:e, 2026, 'PAYE', 'CARRY_OVER', 5, '2026-01-01', "
                "'2026-03-31', 'dup')"),
                {"e": emp["employee_id"]})


@pytest.mark.identity("admin")
def test_approving_a_request_in_a_closed_year_is_refused(client, database, identities):
    """Approving a leave request for a closed year is refused with
    leave.year_closed — the lazy close computed the CARRY_OVER once and the
    ledger is append-only, so a silent approval would leave it stale."""
    from app.core.identity import set_identity

    emp = identities["employee"]

    # 1. Trigger the close of 2025 by reading a 2026 balance as the employee.
    set_identity(emp["user_id"], "employee")
    r = client.get("/api/leaves/balances", headers=emp["headers"],
                   params={"year": 2026, "employee_id": emp["employee_id"]})
    assert r.status_code == 200, r.text

    # 2. Insert a pending 2025 request (year 2025 is now closed).
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_requests "
            "(employee_id, date_debut, date_fin, type_conge, statut) "
            "VALUES (:e, '2025-06-02', '2025-06-03', 'PAYE', 'EN_ATTENTE')"),
            {"e": emp["employee_id"]})
        rid = c.execute(text(
            "SELECT currval(pg_get_serial_sequence('leave_requests', 'id'))")).scalar()

    # 3. Try to approve as admin.
    set_identity(identities["admin"]["user_id"], "admin")
    r = client.post(f"/api/leave-requests/{rid}/approve",
                    headers=identities["admin"]["headers"])
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "leave.year_closed"


@pytest.mark.identity("admin")
def test_a_year_with_a_pending_request_stays_open_until_decided(client, database, identities):
    """A December request still pending on the first read of the new year
    keeps that year open: it can still be approved, and the first read after
    the decision closes the year with those days counted."""
    from app.core.identity import set_identity

    emp = identities["employee"]
    eid = emp["employee_id"]
    with database.begin() as c:
        c.execute(text("UPDATE employees SET hired_on = '2025-01-01' WHERE id = :e"),
                  {"e": eid})
    try:
        with database.begin() as c:
            # 10 working days approved in February 2025
            c.execute(text(
                "INSERT INTO leave_requests "
                "(employee_id, date_debut, date_fin, type_conge, statut, valide_par_id) "
                "VALUES (:e, '2025-02-03', '2025-02-14', 'PAYE', 'APPROUVE', 'TEST-ADMIN')"),
                {"e": eid})
            # Mon 29 - Wed 31 December 2025: 3 working days, still pending
            c.execute(text(
                "INSERT INTO leave_requests "
                "(employee_id, date_debut, date_fin, type_conge, statut) "
                "VALUES (:e, '2025-12-29', '2025-12-31', 'PAYE', 'EN_ATTENTE')"),
                {"e": eid})
            rid = c.execute(text(
                "SELECT currval(pg_get_serial_sequence('leave_requests', 'id'))")).scalar()

        def carry_rows():
            with database.connect() as c:
                return c.execute(text(
                    "SELECT days FROM leave_movements "
                    "WHERE employee_id = :e AND year = 2026 AND kind = 'CARRY_OVER'"),
                    {"e": eid}).scalars().all()

        # 1. First read of 2026: 2025 has a pending request, so it stays open.
        set_identity(emp["user_id"], "employee")
        _bal(client, emp, 2026)
        assert carry_rows() == []

        # 2. The admin can still approve it.
        set_identity(identities["admin"]["user_id"], "admin")
        r = client.post(f"/api/leave-requests/{rid}/approve",
                        headers=identities["admin"]["headers"])
        assert r.status_code == 200, r.text

        # 3. Next read closes 2025 with the 3 December days counted: 21 - 10 - 3 = 8.
        set_identity(emp["user_id"], "employee")
        _bal(client, emp, 2026)
        assert [Decimal(d) for d in carry_rows()] == [Decimal(8)]
    finally:
        with database.begin() as c:
            c.execute(text("UPDATE employees SET hired_on = '2024-01-01' WHERE id = :e"),
                      {"e": eid})
