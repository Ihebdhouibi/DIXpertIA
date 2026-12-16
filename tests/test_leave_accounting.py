"""Leave accounting part 1 (#254): public holidays, working week, half days."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest





@pytest.fixture(scope="module")
def lb():
    """Import leave_balance lazily so its transitive import of
    app.core.database does not happen at collection time - before the
    session `database` fixture points DATABASE_URL at the test database.
    A module-level import would freeze the engine on the dev DB and every
    client test would 401 (TEST-ADMIN does not exist there)."""
    from app.services import leave_balance
    return leave_balance
# --- Pure (no DB) ------------------------------------------------------------------

def test_a_holiday_is_not_counted(lb):
    # Mon 16 to Fri 20 March 2026, 20 March (Friday) a holiday.
    assert date(2026, 3, 20).weekday() == 4
    assert lb.leave_days(date(2026, 3, 16), date(2026, 3, 20),
                      frozenset({date(2026, 3, 20)})) == 4


def test_a_weekend_is_not_counted(lb):
    assert lb.leave_days(date(2026, 3, 20), date(2026, 3, 23)) == 2


def test_a_holiday_on_a_weekend_is_not_subtracted_twice(lb):
    # Sat 21 is a holiday, but a weekend: still 5 for the week.
    assert lb.leave_days(date(2026, 3, 16), date(2026, 3, 22),
                      frozenset({date(2026, 3, 21)})) == 5


def test_saturday_counts_in_a_six_day_week(lb):
    sat = date(2026, 3, 21)
    assert lb.leave_days(sat, sat, week="MON_FRI") == 0
    assert lb.leave_days(sat, sat, week="MON_SAT") == 1


def test_half_days(lb):
    assert lb.leave_days(date(2026, 3, 16), date(2026, 3, 18),
                      start_half=True) == Decimal("2.5")
    assert lb.leave_days(date(2026, 3, 16), date(2026, 3, 18),
                      start_half=True, end_half=True) == 2
    assert lb.leave_days(date(2026, 3, 16), date(2026, 3, 16),
                      start_half=True) == Decimal("0.5")


def test_a_half_day_on_a_holiday_removes_nothing(lb):
    h = frozenset({date(2026, 3, 16)})
    assert lb.leave_days(date(2026, 3, 16), date(2026, 3, 17), h,
                      start_half=True) == 1


def test_a_request_spanning_two_years_a_holiday_and_a_weekend(lb):
    # Thu 31 Dec 2026 → Tue 5 Jan 2027, 1 Jan a holiday.
    # 2026: Thu 31 = 1. 2027: Fri 1 holiday, Sat/Sun, Mon 4, Tue 5 = 2.
    assert date(2026, 12, 31).weekday() == 3
    req = SimpleNamespace(date_debut=date(2026, 12, 31),
                          date_fin=date(2027, 1, 5),
                          start_half=False, end_half=False)
    holidays = frozenset({date(2027, 1, 1)})
    assert lb.days_in_year(req, 2026, holidays, "MON_FRI") == 1
    assert lb.days_in_year(req, 2027, holidays, "MON_FRI") == 2


# --- DB-level ----------------------------------------------------------------------

def _as_app_role(user_id, role):
    import os
    from sqlalchemy import create_engine, text
    engine = create_engine(os.environ["DATABASE_URL"])
    conn = engine.connect()
    conn.execute(text("SELECT set_config('app.user_id', :u, false), "
                      "set_config('app.user_role', :r, false)"),
                 {"u": user_id or "", "r": role or ""})
    conn.commit()
    return engine, conn


def test_public_holiday_day_is_unique(database):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    with database.begin() as c:
        c.execute(text("INSERT INTO public_holidays (day, label_fr, label_en) "
                       "VALUES ('2026-07-04', 'T', 'T')"))
    with pytest.raises(DBAPIError):
        with database.begin() as c:
            c.execute(text("INSERT INTO public_holidays (day, label_fr, label_en) "
                           "VALUES ('2026-07-04', 'T2', 'T2')"))


def test_only_one_leave_settings_row(database):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    with pytest.raises(DBAPIError):
        with database.begin() as c:
            c.execute(text("INSERT INTO leave_settings (id, working_days) "
                           "VALUES (true, 'MON_FRI')"))


def test_employee_cannot_write_public_holidays(database, identities):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    who = identities["employee"]
    engine, conn = _as_app_role(who["user_id"], "employee")
    try:
        with pytest.raises(DBAPIError) as refused:
            conn.execute(text("INSERT INTO public_holidays (day, label_fr, label_en) "
                              "VALUES ('2026-08-15', 'T', 'T')"))
        assert refused.value.orig.pgcode == "42501"
    finally:
        conn.close()
        engine.dispose()


def test_employee_cannot_write_leave_settings(database, identities):
    from sqlalchemy import text
    who = identities["employee"]
    engine, conn = _as_app_role(who["user_id"], "employee")
    try:
        before = conn.execute(text("SELECT working_days FROM leave_settings")).scalar()
        result = conn.execute(text("UPDATE leave_settings SET working_days = 'MON_SAT'"))
        conn.commit()
        # The admin-write USING clause filters the single row out -> 0 affected.
        assert result.rowcount == 0
        after = conn.execute(text("SELECT working_days FROM leave_settings")).scalar()
        assert after == before == "MON_FRI"
    finally:
        conn.close()
        engine.dispose()


# --- API-level ---------------------------------------------------------------------

@pytest.mark.identity("admin")
def test_admin_creates_and_deletes_a_holiday(client, identities):
    h = identities["admin"]["headers"]
    r = client.post("/api/public-holidays", headers=h, json={
        "day": "2026-06-15", "labelFr": "Fête", "labelEn": "Feast"})
    assert r.status_code == 201, r.text
    hid = r.json()["id"]
    assert client.delete(f"/api/public-holidays/{hid}", headers=h).status_code == 204


@pytest.mark.identity("admin")
def test_creating_a_duplicate_holiday_is_409(client, identities):
    h = identities["admin"]["headers"]
    payload = {"day": "2026-06-20", "labelFr": "T", "labelEn": "T"}
    # Create it first: the test must not depend on the migration's seed row for
    # 1 Jan 2026, because the authorisation matrix deletes id=1 (which is the
    # seed's first row) earlier in the full suite run.
    assert client.post("/api/public-holidays", headers=h, json=payload).status_code == 201
    r = client.post("/api/public-holidays", headers=h, json=payload)
    assert r.status_code == 409


@pytest.mark.identity("admin")
def test_deleting_unknown_holiday_is_404(client, identities):
    assert client.delete("/api/public-holidays/999999",
                         headers=identities["admin"]["headers"]).status_code == 404


@pytest.mark.identity("employee")
def test_employee_cannot_create_a_holiday(client, identities):
    assert client.post("/api/public-holidays",
                       headers=identities["employee"]["headers"],
                       json={"day": "2026-06-16", "labelFr": "T", "labelEn": "T"},
                       ).status_code == 403


@pytest.mark.identity("admin")
def test_admin_changes_working_week(client, identities):
    h = identities["admin"]["headers"]
    assert client.put("/api/leave-settings", headers=h,
                      json={"workingDays": "MON_SAT"}).json()["workingDays"] == "MON_SAT"
    # Restore.
    client.put("/api/leave-settings", headers=h, json={"workingDays": "MON_FRI"})


@pytest.mark.identity("employee")
def test_employee_reads_settings_and_holidays(client, identities):
    h = identities["employee"]["headers"]
    assert client.get("/api/leave-settings", headers=h).status_code == 200
    assert client.get("/api/public-holidays", headers=h,
                      params={"year": 2026}).status_code == 200
