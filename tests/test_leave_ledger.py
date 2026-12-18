"""Leave movements ledger (#254 part 2a)."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

RLS_REFUSED = "42501"


def _as_app_role(user_id, role):
    import os
    from sqlalchemy import create_engine
    engine = create_engine(os.environ["DATABASE_URL"])
    conn = engine.connect()
    conn.execute(text("SELECT set_config('app.user_id', :u, false), "
                      "set_config('app.user_role', :r, false)"),
                 {"u": user_id or "", "r": role or ""})
    conn.commit()
    return engine, conn


# --- The #121 → ledger invariant (acceptance criterion) ---------------------------

def test_migrated_entitlements_match_their_ledger_movements(database, identities):
    """An entitlement row, migrated by the 2a backfill SQL, yields the same
    figure as an ACCRUAL movement of the same number of days.
    """
    emp = identities["employee"]["employee_id"]
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_entitlements (employee_id, year, type_conge, days) "
            "VALUES (:e, 2025, 'PAYE', 21.5)"), {"e": emp})
    # Run the exact SQL the 2a migration uses.
    with database.begin() as c:
        c.execute(text("""
            INSERT INTO leave_movements
                (employee_id, year, type_conge, kind, days, effective_date, reason)
            SELECT employee_id, year, type_conge, 'ACCRUAL', days,
                   make_date(year, 1, 1),
                   'migrated from leave_entitlements (#121)'
            FROM leave_entitlements
            ON CONFLICT (employee_id, year, type_conge) WHERE kind = 'ACCRUAL' DO NOTHING
        """))
    with database.connect() as c:
        old = c.execute(text(
            "SELECT days FROM leave_entitlements WHERE employee_id = :e AND year = 2025"),
            {"e": emp}).scalar()
        ledger = c.execute(text(
            "SELECT SUM(days) FROM leave_movements "
            "WHERE employee_id = :e AND year = 2025 AND type_conge = 'PAYE'"),
            {"e": emp}).scalar()
    assert Decimal(ledger) == old


# --- Append-only -----------------------------------------------------------------

def test_movements_cannot_be_updated(database, identities):
    emp = identities["employee"]["employee_id"]
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_movements (employee_id, year, type_conge, kind, days, effective_date, reason) "
            "VALUES (:e, 2025, 'PAYE', 'ADJUSTMENT', 1, :d, 'seed')"),
            {"e": emp, "d": date(2025, 6, 1)})
    with pytest.raises(DBAPIError, match="append-only"):
        with database.begin() as c:
            c.execute(text("UPDATE leave_movements SET days = 2 WHERE employee_id = :e"),
                      {"e": emp})


def test_movements_cannot_be_deleted(database, identities):
    emp = identities["employee"]["employee_id"]
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_movements (employee_id, year, type_conge, kind, days, effective_date, reason) "
            "VALUES (:e, 2025, 'PAYE', 'ADJUSTMENT', 1, :d, 'seed')"),
            {"e": emp, "d": date(2025, 6, 1)})
    with pytest.raises(DBAPIError, match="append-only"):
        with database.begin() as c:
            c.execute(text("DELETE FROM leave_movements WHERE employee_id = :e"), {"e": emp})


# --- One ACCRUAL per year --------------------------------------------------------

def test_second_accrual_for_same_year_is_refused(database, identities):
    emp = identities["employee"]["employee_id"]
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_movements (employee_id, year, type_conge, kind, days, effective_date, reason) "
            "VALUES (:e, 2025, 'PAYE', 'ACCRUAL', 21, :d, 'first')"),
            {"e": emp, "d": date(2025, 1, 1)})
    with pytest.raises(DBAPIError):
        with database.begin() as c:
            c.execute(text(
                "INSERT INTO leave_movements (employee_id, year, type_conge, kind, days, effective_date, reason) "
                "VALUES (:e, 2025, 'PAYE', 'ACCRUAL', 21, :d, 'dup')"),
                {"e": emp, "d": date(2025, 1, 1)})


# --- RLS -------------------------------------------------------------------------

def test_employee_cannot_insert_an_accrual_above_their_entitlement(database, identities):
    who = identities["employee"]
    engine, conn = _as_app_role(who["user_id"], "employee")
    try:
        with pytest.raises(DBAPIError) as refused:
            conn.execute(text(
                "INSERT INTO leave_movements (employee_id, year, type_conge, kind, days, effective_date, reason) "
                "VALUES (:e, 2025, 'PAYE', 'ACCRUAL', 99, :d, 'cheat')"),
                {"e": who["employee_id"], "d": date(2025, 1, 1)})
        assert refused.value.orig.pgcode == RLS_REFUSED
        conn.rollback()
    finally:
        conn.close()
        engine.dispose()


def test_employee_cannot_insert_an_adjustment(database, identities):
    who = identities["employee"]
    engine, conn = _as_app_role(who["user_id"], "employee")
    try:
        with pytest.raises(DBAPIError) as refused:
            conn.execute(text(
                "INSERT INTO leave_movements (employee_id, year, type_conge, kind, days, effective_date, reason) "
                "VALUES (:e, 2025, 'PAYE', 'ADJUSTMENT', 5, :d, 'nope')"),
                {"e": who["employee_id"], "d": date(2025, 1, 1)})
        assert refused.value.orig.pgcode == RLS_REFUSED
        conn.rollback()
    finally:
        conn.close()
        engine.dispose()
