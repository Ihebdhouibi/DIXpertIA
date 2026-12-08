"""The new invoice workflow (#265): admin validates, accountant flags.

Replaces the old submit/approve/reject tests. The admin validates and
numbers a draft, then sends it. The accountant reviews it after issue,
flagging an error with a mandatory comment. An admin can mark the flag as
handled, and the accountant can flag again afterwards.
"""
import pytest
from sqlalchemy import text

from invoice_flow import draft, sent, validate


# --- Fixtures ---------------------------------------------------------------

@pytest.fixture
def admin(identities):
    """Admin headers, ready to pass to the test client."""
    return identities["admin"]["headers"]


@pytest.fixture
def accountant(identities):
    """Accountant headers."""
    return identities["accountant"]["headers"]


@pytest.fixture
def a_client(client, admin):
    """A client to issue invoices to."""
    return client.post("/api/clients", headers=admin, json={
        "nom": "Acme Review", "email": "acme@review.tn",
        "telephone": "+216 70 000 000", "adresse": "Tunis",
    }).json()["id"]


@pytest.fixture
def a_draft(client, admin, a_client):
    """A draft invoice, created but not yet validated."""
    return draft(client, admin, a_client).json()


@pytest.fixture
def a_sent_invoice(client, identities, a_client):
    """A sent invoice (validated + sent), ready to be flagged."""
    return sent(client, identities, a_client)


# --- Helpers ----------------------------------------------------------------

def _act(client, headers, invoice_id, action, **body):
    """POST /api/invoices/<id>/<action> with optional JSON body."""
    return client.post(f"/api/invoices/{invoice_id}/{action}",
                       headers=headers, json=body or None)


def _open_flags(database, invoice_id):
    with database.connect() as c:
        return c.execute(text(
            "SELECT count(*) FROM invoice_flags "
            "WHERE invoice_id = :i AND handled_at IS NULL"),
            {"i": invoice_id}).scalar_one()


def _all_flags(database, invoice_id):
    with database.connect() as c:
        return c.execute(text(
            "SELECT count(*) FROM invoice_flags WHERE invoice_id = :i"),
            {"i": invoice_id}).scalar_one()


# =============================================================================
#  Database rules
# =============================================================================




def test_a_validated_invoice_cannot_be_edited(client, admin, a_draft, database):
    """After validation, the invoice is frozen: the trigger refuses to change
    its totals or due date, even through SQL."""
    assert validate(client, admin, a_draft["id"]).status_code == 200
    with database.connect() as c:
        with pytest.raises(Exception, match="under review|no longer a draft|cannot be edited"):
            c.execute(text(
                "UPDATE invoices SET montant_ttc = montant_ttc + 1 WHERE id = :i"),
                {"i": int(a_draft["id"])})




# =============================================================================
# Flag — comment rules
# =============================================================================

def test_flag_needs_a_comment(client, accountant, a_sent_invoice):
    """An empty comment is refused by the schema (422)."""
    res = _act(client, accountant, a_sent_invoice["id"], "flag", comment="")
    assert res.status_code == 422


def test_flag_needs_a_non_blank_comment(client, accountant, a_sent_invoice, database):
    """A blank-only comment is refused (409 or 422; the DB CHECK catches it)."""
    res = _act(client, accountant, a_sent_invoice["id"], "flag", comment="   ")
    assert res.status_code in (409, 422)
    assert _open_flags(database, int(a_sent_invoice["id"])) == 0


# =============================================================================
# Flag — only on outgoing + numbered + not cancelled
# =============================================================================

def test_flag_refused_on_a_draft(client, accountant, a_draft):
    """No number yet: nothing to flag."""
    res = _act(client, accountant, a_draft["id"], "flag", comment="Wrong amount")
    assert res.status_code == 409
    assert res.json().get("code") == "invoice.cannot_flag_unvalidated"


def test_flag_refused_on_a_supplier_bill(client, admin, accountant):
    """Supplier bills are never flagged: they are not reviewed by the
    accountant."""
    supplier = client.post("/api/suppliers", headers=admin,
                           json={"nom": "Acme Supplier"}).json()
    bill = client.post("/api/supplier-invoices", headers=admin, json={
        "supplier_id": supplier["id"], "supplier_reference": "S-REV-001",
        "date_emission": "2026-12-01", "date_echeance": "2026-12-31",
        "montant_ht": 100, "montant_ttc": 119, "items": [],
    }).json()
    res = _act(client, accountant, bill["id"], "flag", comment="Wrong amount")
    assert res.status_code == 409


def test_flag_refused_on_a_cancelled_invoice(client, admin, accountant,
                                             a_sent_invoice, database):
    """A cancelled invoice cannot be flagged anymore."""
    assert _act(client, admin, a_sent_invoice["id"], "cancel",
                reason="Client withdrew").status_code == 200
    res = _act(client, accountant, a_sent_invoice["id"], "flag",
               comment="Wrong amount")
    assert res.status_code == 409
    assert _open_flags(database, int(a_sent_invoice["id"])) == 0


# =============================================================================
# Flag — notifications + audit
# =============================================================================

def test_flag_notifies_the_admins(client, admin, accountant, a_sent_invoice):
    """Every admin receives one `invoice_flagged` notification with the
    comment. The accountant who flagged is excluded."""
    assert _act(client, accountant, a_sent_invoice["id"], "flag",
                comment="Wrong VAT rate on line 1").status_code == 200

    admin_notifs = client.get("/api/notifications", headers=admin).json()
    flagged_admin = [n for n in admin_notifs if n.get("kind") == "invoice_flagged"]
    assert len(flagged_admin) == 1, (
        f"Expected 1 admin notification, got {len(flagged_admin)}")

    acc_notifs = client.get("/api/notifications", headers=accountant).json()
    flagged_acc = [n for n in acc_notifs if n.get("kind") == "invoice_flagged"]
    assert flagged_acc == [], "The accountant should not be notified of their own flag"


def test_flag_records_an_audit_event(client, admin, accountant, a_sent_invoice):
    """The flag appears in the invoice's history (read from audit_events)."""
    assert _act(client, accountant, a_sent_invoice["id"], "flag",
                comment="Wrong amount").status_code == 200

    history = client.get(f"/api/invoices/{a_sent_invoice['id']}/history",
                         headers=admin).json()
    actions = [h["action"] for h in history]
    assert "invoice.flagged" in actions


def test_handle_flag_records_an_audit_event(client, admin, accountant, a_sent_invoice):
    """Marking the flag as handled also appears in the invoice's history."""
    _act(client, accountant, a_sent_invoice["id"], "flag", comment="Wrong amount")
    assert _act(client, admin, a_sent_invoice["id"], "handle-flag").status_code == 200

    history = client.get(f"/api/invoices/{a_sent_invoice['id']}/history",
                         headers=admin).json()
    actions = [h["action"] for h in history]
    assert "invoice.flag_handled" in actions


# =============================================================================
# Flag — lifecycle (handled, then re-flag, uniqueness)
# =============================================================================

def test_flag_can_be_handled_then_flagged_again(client, admin, accountant,
                                                a_sent_invoice, database):
    """After a flag is handled, the same invoice can be flagged again. The
    table keeps both rows, so the history is complete."""
    invoice_id = int(a_sent_invoice["id"])

    assert _act(client, accountant, invoice_id, "flag",
                comment="First error").status_code == 200
    assert _open_flags(database, invoice_id) == 1
    assert _all_flags(database, invoice_id) == 1

    assert _act(client, admin, invoice_id, "handle-flag").status_code == 200
    assert _open_flags(database, invoice_id) == 0
    assert _all_flags(database, invoice_id) == 1

    assert _act(client, accountant, invoice_id, "flag",
                comment="Second error").status_code == 200
    assert _open_flags(database, invoice_id) == 1
    assert _all_flags(database, invoice_id) == 2


def test_only_one_open_flag_at_a_time(client, accountant, a_sent_invoice):
    """Two flags in a row without handling the first: the second is refused,
    and the code names the reason."""
    invoice_id = a_sent_invoice["id"]
    assert _act(client, accountant, invoice_id, "flag", comment="First").status_code == 200

    res = _act(client, accountant, invoice_id, "flag", comment="Second")
    assert res.status_code == 409
    assert res.json().get("code") == "invoice.already_flagged"


def test_handle_flag_twice_is_refused(client, admin, accountant, a_sent_invoice):
    """Once handled, the same flag cannot be marked handled again."""
    invoice_id = a_sent_invoice["id"]
    _act(client, accountant, invoice_id, "flag", comment="Error")
    assert _act(client, admin, invoice_id, "handle-flag").status_code == 200

    res = _act(client, admin, invoice_id, "handle-flag")
    assert res.status_code == 409
    assert res.json().get("code") == "invoice.not_flagged"


def test_handle_flag_without_a_flag_is_refused(client, admin, a_sent_invoice):
    """No open flag: the admin cannot mark it as handled."""
    res = _act(client, admin, a_sent_invoice["id"], "handle-flag")
    assert res.status_code == 409
    assert res.json().get("code") == "invoice.not_flagged"


# =============================================================================
# Authorization matrix for the 3 new routes
# =============================================================================

@pytest.mark.parametrize("action,allowed_roles", [
    ("validate",     {"admin"}),
    ("flag",         {"accountant"}),
    ("handle-flag",  {"admin"}),
])
def test_authorization_matrix(client, identities, a_sent_invoice,
                              action, allowed_roles):
    """Each identity either passes the guard or is cleanly refused (401/403)."""
    for role in ("admin", "accountant", "employee", "anonymous"):
        headers = identities[role]["headers"]
        response = client.post(
            f"/api/invoices/{a_sent_invoice['id']}/{action}",
            headers=headers, json={"comment": "test"} if action == "flag" else None,
        )
        if role in allowed_roles:
            assert response.status_code not in (401, 403), (
                f"{action} as {role}: got {response.status_code}, expected to pass the guard")
        else:
            assert response.status_code in (401, 403), (
                f"{action} as {role}: got {response.status_code}, expected a clean refusal")
