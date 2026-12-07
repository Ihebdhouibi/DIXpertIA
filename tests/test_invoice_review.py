"""The new post-issue review flow (#265)."""
from invoice_flow import draft, sent

def test_admin_validates_without_accountant(client, admin, identities):
    created = draft(client, admin, 1)
    res = client.post(f"/api/invoices/{created.json()['id']}/validate", headers=admin)
    assert res.status_code == 200
    assert res.json()["id"].startswith("FA-")
    assert res.json()["reviewStatus"] == "NONE"

def test_accountant_flags_issued_invoice(client, admin, identities):
    accountant = identities["accountant"]["headers"]
    invoice = sent(client, admin, 1)
    res = client.post(f"/api/invoices/{invoice.json()['id']}/flag", headers=accountant,
                      json={"comment": "Wrong amount."})
    assert res.status_code == 200
    assert res.json()["reviewStatus"] == "FLAGGED"

def test_admin_handles_flag(client, admin, identities):
    accountant = identities["accountant"]["headers"]
    invoice = sent(client, admin, 1)
    client.post(f"/api/invoices/{invoice.json()['id']}/flag", headers=accountant,
                json={"comment": "Wrong amount."})

    res = client.post(f"/api/invoices/{invoice.json()['id']}/handle-flag", headers=admin)
    assert res.status_code == 200
    assert res.json()["reviewStatus"] == "HANDLED"

def test_accountant_cannot_validate(client, admin, identities):
    accountant = identities["accountant"]["headers"]
    created = draft(client, admin, 1)
    res = client.post(f"/api/invoices/{created.json()['id']}/validate", headers=accountant)
    assert res.status_code == 403
