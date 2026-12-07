"""Helpers for the invoice workflow tests (#265)."""
from datetime import date, timedelta
from io import BytesIO
from pypdf import PdfReader

def _get_headers(auth):
    if isinstance(auth, dict) and "admin" in auth:
        return auth["admin"]["headers"]
    return auth

def draft(client, identities, client_id, amount=1000):
    admin = _get_headers(identities)
    res = client.post("/api/invoices", headers=admin, json={
        "client_id": client_id,
        "date_echeance": (date.today() + timedelta(days=30)).isoformat(),
        "items": [{"designation": "Test", "quantite": 1, "prix_unitaire": amount, "taux_tva": 19}]
    })
    assert res.status_code == 201, res.text
    return res

def validate(client, identities, invoice_id):
    admin = _get_headers(identities)
    res = client.post(f"/api/invoices/{invoice_id}/validate", headers=admin)
    assert res.status_code == 200, res.text
    return res

def numbered(client, identities, client_id, amount=1000):
    created = draft(client, identities, client_id, amount)
    return validate(client, identities, created.json()["id"])

def sent(client, identities, client_id, amount=1000):
    invoice = numbered(client, identities, client_id, amount)
    admin = _get_headers(identities)
    res = client.post(f"/api/invoices/{invoice.json()['id']}/send", headers=admin)
    assert res.status_code == 200, res.text
    return res

# --- Compatibility aliases for old tests ---
def submit(client, identities, invoice_id):
    return validate(client, identities, invoice_id)

def approve(client, identities, invoice_id):
    return validate(client, identities, invoice_id)

# --- PDF Helper ---
def pdf_text(pdf: bytes) -> bytes:
    """Extracts the raw text from a PDF byte stream for assertions."""
    reader = PdfReader(BytesIO(pdf))
    text = "\n".join(page.extract_text() for page in reader.pages).strip()
    return text.encode("utf-8")
