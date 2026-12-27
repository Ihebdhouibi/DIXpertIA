"""Leave admin endpoints (#254 part 2d): employee edit, ledger read, ADJUSTMENT."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text


@pytest.fixture(autouse=True)
def _restore_left_on(database, identities):
    """employees is a shared fixture (not truncated between tests).

    The 2d PATCH test sets left_on = 2026-06-30. Without restoring it, later
    files see a half-year employee: months_worked(2026) = 6 → accrual 10.5
    instead of 21 (carry-over and ledger tests failed in CI for this reason).
    """
    yield
    with database.begin() as c:
        c.execute(text("UPDATE employees SET left_on = NULL WHERE id = :e"),
                  {"e": identities["employee"]["employee_id"]})

# --- PATCH /api/employees/{id} ----------------------------------------------------

@pytest.mark.identity("admin")
def test_admin_sets_left_on_and_it_is_audited(client, database, identities):
    emp = identities["employee"]
    r = client.patch(f"/api/employees/{emp['employee_id']}",
                     headers=identities["admin"]["headers"],
                     json={"leftOn": "2026-06-30"})
    assert r.status_code == 200, r.text
    assert r.json()["leftOn"] == "2026-06-30"

    with database.connect() as c:
        row = c.execute(text(
            "SELECT action, after FROM audit_events "
            "WHERE entity = 'employee' AND entity_id = :e "
            "AND action = 'employee.updated' ORDER BY id DESC LIMIT 1"),
            {"e": str(emp["employee_id"])}).first()
    assert row is not None and row.action == "employee.updated"
    assert row.after["left_on"] == "2026-06-30"


@pytest.mark.identity("admin")
def test_left_on_before_hire_is_refused(client, identities):
    emp = identities["employee"]
    r = client.patch(f"/api/employees/{emp['employee_id']}",
                     headers=identities["admin"]["headers"],
                     json={"leftOn": "2020-01-01"})   # hired 2024-01-01 (fixture)
    assert r.status_code == 422
    assert r.json()["code"] == "employee.left_before_hire"


@pytest.mark.identity("admin")
def test_left_on_can_be_cleared_and_absent_means_unchanged(client, identities):
    """A leaving date set by mistake is removable: null clears it, while a
    body without leftOn leaves it as it is."""
    emp = identities["employee"]
    url, h = f"/api/employees/{emp['employee_id']}", identities["admin"]["headers"]
    assert client.patch(url, headers=h, json={"leftOn": "2026-06-30"}).status_code == 200

    r = client.patch(url, headers=h, json={"annualEntitlementDays": 21})
    assert r.status_code == 200, r.text
    assert r.json()["leftOn"] == "2026-06-30"

    r = client.patch(url, headers=h, json={"leftOn": None})
    assert r.status_code == 200, r.text
    assert r.json()["leftOn"] is None


@pytest.mark.identity("admin")
def test_adjustment_year_and_kind_filter_are_validated(client, identities):
    emp = identities["employee"]
    base, h = f"/api/employees/{emp['employee_id']}/leave-movements", identities["admin"]["headers"]
    r = client.post(base, headers=h, json={"year": 1900, "days": 1, "reason": "typo"})
    assert r.status_code == 422
    assert client.get(base, headers=h, params={"kind": "TAKEN"}).status_code == 422


@pytest.mark.identity("admin")
def test_entitlement_range_is_validated_by_schema(client, identities):
    emp = identities["employee"]
    r = client.patch(f"/api/employees/{emp['employee_id']}",
                     headers=identities["admin"]["headers"],
                     json={"annualEntitlementDays": 999})
    assert r.status_code == 422   # Pydantic validation — no `code` key


@pytest.mark.identity("admin")
def test_patching_an_unknown_employee_is_404(client, identities):
    r = client.patch("/api/employees/999999",
                     headers=identities["admin"]["headers"],
                     json={"jobTitle": "Ghost"})
    assert r.status_code == 404
    assert r.json()["code"] == "employee.not_found"


@pytest.mark.identity("employee")
def test_an_employee_cannot_patch_an_employee(client, identities):
    r = client.patch(f"/api/employees/{identities['employee']['employee_id']}",
                     headers=identities["employee"]["headers"],
                     json={"jobTitle": "Manager"})
    assert r.status_code == 403


# --- GET /api/employees/{id}/leave-movements --------------------------------------

def _seed_movement(database, employee_id, year, kind, days, reason=None, valid_until=None):
    with database.begin() as c:
        c.execute(text(
            "INSERT INTO leave_movements "
            "(employee_id, year, type_conge, kind, days, effective_date, "
            "valid_until, reason) "
            "VALUES (:e, :y, 'PAYE', :k, :d, :ed, :vu, :r)"),
            {"e": employee_id, "y": year, "k": kind, "d": days,
             "ed": date(year, 1, 1), "vu": valid_until, "r": reason})


@pytest.mark.identity("admin")
def test_admin_reads_the_ledger_newest_first(client, database, identities):
    emp = identities["employee"]
    eid = emp["employee_id"]
    _seed_movement(database, eid, 2025, "ACCRUAL", 21,
                   reason="migrated from leave_entitlements (#121)")
    _seed_movement(database, eid, 2026, "ADJUSTMENT", 2, reason="admin bonus")
    r = client.get(f"/api/employees/{eid}/leave-movements",
                   headers=identities["admin"]["headers"])
    assert r.status_code == 200, r.text
    kinds = [row["kind"] for row in r.json()]
    # effective_date desc: 2026 ADJUSTMENT before 2025 ACCRUAL
    assert kinds == ["ADJUSTMENT", "ACCRUAL"]


@pytest.mark.identity("admin")
def test_filters_by_year_and_kind(client, database, identities):
    emp = identities["employee"]
    eid = emp["employee_id"]
    _seed_movement(database, eid, 2025, "ACCRUAL", 21)
    _seed_movement(database, eid, 2026, "ADJUSTMENT", 2, reason="bonus")
    _seed_movement(database, eid, 2026, "CARRY_OVER", 5, valid_until=date(2026, 3, 31))
    r = client.get(f"/api/employees/{eid}/leave-movements",
                   headers=identities["admin"]["headers"],
                   params={"year": 2026, "kind": "ADJUSTMENT"})
    assert r.status_code == 200
    assert len(r.json()) == 1
    assert r.json()[0]["kind"] == "ADJUSTMENT"


@pytest.mark.identity("admin")
def test_unknown_employee_movements_is_404(client, identities):
    r = client.get("/api/employees/999999/leave-movements",
                   headers=identities["admin"]["headers"])
    assert r.status_code == 404
    assert r.json()["code"] == "employee.not_found"


@pytest.mark.identity("employee")
def test_an_employee_cannot_read_the_ledger(client, identities):
    emp = identities["employee"]
    r = client.get(f"/api/employees/{emp['employee_id']}/leave-movements",
                   headers=emp["headers"])
    assert r.status_code == 403


# --- POST /api/employees/{id}/leave-movements -------------------------------------

@pytest.mark.identity("admin")
def test_admin_creates_an_adjustment_with_audit(client, database, identities):
    emp = identities["employee"]
    eid = emp["employee_id"]
    r = client.post(f"/api/employees/{eid}/leave-movements",
                    headers=identities["admin"]["headers"],
                    json={"year": 2026, "days": 2, "reason": "overtime compensation"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "ADJUSTMENT"
    assert Decimal(str(body["days"])) == Decimal("2")
    assert body["reason"] == "overtime compensation"

    with database.connect() as c:
        row = c.execute(text(
            "SELECT action FROM audit_events WHERE entity = 'leave_movement' "
            "AND entity_id = :i ORDER BY id DESC LIMIT 1"),
            {"i": str(body["id"])}).first()
    assert row is not None and row.action == "leave_movement.created"


@pytest.mark.identity("admin")
def test_zero_days_is_refused(client, identities):
    emp = identities["employee"]
    r = client.post(f"/api/employees/{emp['employee_id']}/leave-movements",
                    headers=identities["admin"]["headers"],
                    json={"year": 2026, "days": 0, "reason": "noop"})
    assert r.status_code == 422
    assert r.json()["code"] == "leave_movement.zero_days"


@pytest.mark.identity("admin")
def test_blank_reason_is_refused(client, identities):
    emp = identities["employee"]
    r = client.post(f"/api/employees/{emp['employee_id']}/leave-movements",
                    headers=identities["admin"]["headers"],
                    json={"year": 2026, "days": 2, "reason": "  "})
    assert r.status_code == 422
    assert r.json()["code"] == "leave_movement.reason_required"


@pytest.mark.identity("admin")
def test_adjustment_on_a_closed_year_is_refused(client, identities):
    emp = identities["employee"]
    eid = emp["employee_id"]
    # Trigger closing of 2025 by reading a 2026 balance.
    client.get("/api/leaves/balances", headers=emp["headers"],
               params={"year": 2026, "employee_id": eid})
    r = client.post(f"/api/employees/{eid}/leave-movements",
                    headers=identities["admin"]["headers"],
                    json={"year": 2025, "days": 2, "reason": "late correction"})
    assert r.status_code == 409
    assert r.json()["code"] == "leave.year_closed"


# --- expiredDays on closed year ---------------------------------------------------

@pytest.mark.identity("employee")
def test_expired_days_shows_the_days_lost_above_the_cap(client, identities):
    """Read 2025 → closes 2024, 2025. 2025: 21 accrual (carry-in from 2024 is
    expired by today), 0 approved → 12 carried to 2026 (cap), 9 expired."""
    emp = identities["employee"]
    r = client.get("/api/leaves/balances", headers=emp["headers"],
                   params={"year": 2025, "employee_id": emp["employee_id"]})
    assert r.status_code == 200, r.text
    paid = next(b for b in r.json()["balances"] if b["type"] == "paye")
    assert paid["expiredDays"] == 9.0
    assert paid["carriedDays"] == 12.0
    assert paid["availableDays"] == 0.0
    assert paid["entitlement"] == 21.0   # 0 approved + 12 carried + 9 expired


@pytest.mark.identity("employee")
def test_expired_days_is_none_for_an_open_year(client, identities):
    emp = identities["employee"]
    r = client.get("/api/leaves/balances", headers=emp["headers"],
                   params={"year": 2026, "employee_id": emp["employee_id"]})
    assert r.status_code == 200
    paid = next(b for b in r.json()["balances"] if b["type"] == "paye")
    assert paid["expiredDays"] is None
