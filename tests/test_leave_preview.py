"""GET /api/leaves/preview — read-only day count for the caller's own record."""
import pytest


def _get(client, who, **params):
    return client.get("/api/leaves/preview", headers=who["headers"], params=params)


@pytest.mark.identity("employee")
def test_normal_week_with_a_holiday(client, identities):
    # Mon 16 → Fri 20 March 2026, 20 March a Friday holiday → 4 working days
    r = _get(client, identities["employee"], start="2026-03-16", end="2026-03-20")
    assert r.status_code == 200
    assert r.json()["days"] == 4


@pytest.mark.identity("employee")
def test_start_half_removes_half(client, identities):
    # Mon → Wed, start half → 2.5
    r = _get(client, identities["employee"],
             start="2026-03-16", end="2026-03-18", startHalf=True)
    assert r.json()["days"] == 2.5


@pytest.mark.identity("employee")
def test_start_and_end_half(client, identities):
    r = _get(client, identities["employee"],
             start="2026-03-16", end="2026-03-18", startHalf=True, endHalf=True)
    assert r.json()["days"] == 2.0


@pytest.mark.identity("employee")
def test_one_day_both_halves_is_refused(client, identities):
    r = _get(client, identities["employee"],
             start="2026-03-16", end="2026-03-16", startHalf=True, endHalf=True)
    assert r.status_code == 422
    assert r.json()["code"] == "leave.half_both"


@pytest.mark.identity("employee")
def test_end_before_start_is_refused(client, identities):
    r = _get(client, identities["employee"], start="2026-03-16", end="2026-03-10")
    assert r.status_code == 422
    assert r.json()["code"] == "leave.end_before_start"


@pytest.mark.identity("employee")
def test_spans_two_years(client, identities):
    # 2025-12-31 (Wed) → 2026-01-05 (Mon). 1 Jan holiday.
    # 2025: 1; 2026: Fri 2, Mon 5 = 2 → total 3
    r = _get(client, identities["employee"], start="2025-12-31", end="2026-01-05")
    assert r.json()["days"] == 3


@pytest.mark.identity("employee")
def test_half_day_on_a_holiday_removes_nothing(client, identities):
    # 1 Jan 2026 is a holiday. startHalf on it removes nothing; 2 Jan is 1 working day.
    r = _get(client, identities["employee"],
             start="2026-01-01", end="2026-01-02", startHalf=True)
    assert r.json()["days"] == 1


@pytest.mark.identity("employee")
def test_single_day_start_half(client, identities):
    r = _get(client, identities["employee"],
             start="2026-03-17", end="2026-03-17", startHalf=True)
    assert r.json()["days"] == 0.5
