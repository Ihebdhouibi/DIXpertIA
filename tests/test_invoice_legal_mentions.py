"""Helpers for the invoice workflow tests (#265).

The new flow: admin validates and numbers a draft, then sends it. The
accountant flags an issued invoice afterwards. See #265.

All helpers accept either the `identities` dict (as fixtures return) or a
raw headers dict (as some older tests build themselves).
"""
from datetime import date, timedelta
from io import BytesIO

from pypdf import PdfReader


def _headers(auth):
    """Return headers no matter what the caller passes.

    - `identities` fixture: a dict with `admin`, `accountant`, `employee` keys,
      each holding a `headers` sub-dict.
    - A raw headers dict: `{"Authorization": "Bearer ..."}` — used directly.
    """
    if isinstance(auth, dict) and "admin" in auth:
        return auth["admin"]["headers"]
    return auth


def draft(client, identities_or_headers, client_id, amount=1000):
    """Create a draft invoice. Returns the `Response` (for `.json()` or `.status_code`)."""
    admin = _headers(identities_or_headers)
    return client.post("/api/invoices", headers=admin, json={
        "client_id": client_id,
        "date_echeance": (date.today() + timedelta(days=30)).isoformat(),
        "items": [{
            "designation": "Consulting",
            "quantite": 1,
            "prix_unitaire": amount,
            "taux_tva": 19,
        }],
    })


def validate(client, identities_or_headers, invoice_id):
    """Admin validates and numbers the invoice. Returns the `Response`."""
    admin = _headers(identities_or_headers)
    return client.post(f"/api/invoices/{invoice_id}/validate", headers=admin)


def submit(client, identities_or_headers, invoice_id):
    """Old name for `validate`. Returns the `Response` (some tests use `.status_code`)."""
    return validate(client, identities_or_headers, invoice_id)


def approve(client, identities_or_headers, invoice_id):
    """Old name for `validate`. Returns the numbered invoice as a dict (some tests use `["numero"]`)."""
    response = validate(client, identities_or_headers, invoice_id)
    assert response.status_code == 201, response.text
    return response.json()

def numbered(client, identities_or_headers, client_id, amount=1000):
    """Create + validate. Returns the invoice JSON (a dict), NOT a Response.

    This is what the existing tests expect: `numbered(...)["numero"]`.
    """
    created = draft(client, identities_or_headers, client_id, amount)
    assert created.status_code == 201, created.text
    validated = validate(client, identities_or_headers, created.json()["id"])
    assert validated.status_code == 200, validated.text
    return validated.json()


def sent(client, identities_or_headers, client_id, amount=1000):
    """Create + validate + send. Returns the invoice JSON (a dict)."""
    invoice = numbered(client, identities_or_headers, client_id, amount)
    admin = _headers(identities_or_headers)
    response = client.post(f"/api/invoices/{invoice['id']}/send", headers=admin)
    assert response.status_code == 200, response.text
    return response.json()


def pdf_text(pdf: bytes) -> bytes:
    """Extract the raw text of a PDF, as bytes (tests compare with b"..." literals)."""
    reader = PdfReader(BytesIO(pdf))
    text = "\n".join(page.extract_text() or "" for page in reader.pages).strip()
    return text.encode("utf-8")
