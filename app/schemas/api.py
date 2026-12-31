"""Translation between the ORM schema and the camelCase API contract.

This is Option C from #37: `app/models/` keeps its normalised schema - real
dates, enums, numerics, foreign keys - and the API keeps the camelCase shape the
frontend already consumes. These schemas are the seam between them.

The alternatives were to rewrite the API onto the ORM names (which would rename
fields across ~10 frontend files, colliding with the v2 rebrand) or to flatten
the ORM onto the API shape (which would discard the normalised model and break
the invoice PDF generator). The seam costs one mapping per entity and leaves
both sides alone.

It also makes the response an allowlist. Every field returned is named here, so
a column added to a model later is not exposed by accident - the failure mode of
the `obj.__dict__` minus denylist approach that leaked password hashes
(AUDIT-DB-020, #35).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.i18n import format_date, format_date_range as _format_date_range, format_month
from app.models.leaves import LeaveStatus, LeaveType

# --- Vocabulary -------------------------------------------------------------
# The database stores French enum values; the frontend's union types are
# English. Mapping them here keeps both stable, and keeps the translation in one
# place instead of scattered through handlers.

LEAVE_TYPE_TO_API = {
    LeaveType.PAYE: "Annual Leave",
    LeaveType.MALADIE: "Sick Leave",
    LeaveType.SANS_SOLDE: "Unpaid Leave",
}
LEAVE_TYPE_FROM_API = {v: k for k, v in LEAVE_TYPE_TO_API.items()}

LEAVE_STATUS_TO_API = {
    LeaveStatus.EN_ATTENTE: "Pending",
    LeaveStatus.APPROUVE: "Approved",
    LeaveStatus.REFUSE: "Rejected",
}
LEAVE_STATUS_FROM_API = {v: k for k, v in LEAVE_STATUS_TO_API.items()}


def format_date_range(start: date, end: date) -> str:
    """Render a range the way the UI displays it, in the request's language (#135)."""
    return _format_date_range(start, end)


# --- Leave requests ---------------------------------------------------------

class LeaveRequestCreate(BaseModel):
    """What a client may send. The employee is taken from the token, never the
    body (#55), so no employeeId field is accepted here."""

    startDate: date
    endDate: date
    type: str = "Annual Leave"
    reason: Optional[str] = ""
    startHalf: bool = False
    endHalf: bool = False

    @model_validator(mode="after")
    def _end_not_before_start(self) -> "LeaveRequestCreate":
        # Mirrors ck_leave_dates. Validating here turns a database error into a
        # 422 naming the field (#58).
        if self.endDate < self.startDate:
            raise ValueError("endDate cannot be before startDate")
        if self.startDate == self.endDate and self.startHalf and self.endHalf:
            raise ValueError("a one-day request cannot be both start and end half")
        return self

    def to_orm_kwargs(self) -> dict:
        return {
            "date_debut": self.startDate,
            "date_fin": self.endDate,
            "type_conge": LEAVE_TYPE_FROM_API.get(self.type, LeaveType.PAYE),
            "motif": self.reason or "",
            "start_half": self.startHalf,
            "end_half": self.endHalf,
        }

def employee_name(employee) -> str:
    """An Employee row's full name; the name lives on its user account."""
    user = getattr(employee, "user", None) if employee else None
    return f"{user.firstName} {user.lastName}".strip() if user else ""


class LeaveRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    employeeId: Optional[int] = None
    employeeName: str = ""
    jobTitle: Optional[str] = None
    type: str
    # `dates` is what the UI renders today.  startDate/endDate are the real
    # columns, exposed so the UI can migrate off the formatted string without a
    # breaking change - the lossy mapping flagged on #37.
    dates: str
    startDate: date
    endDate: date
    startHalf: bool = False
    endHalf: bool = False
    # Working days, counted like the balance (#121): the two never disagree.
    duration: float
    status: str
    reason: Optional[str] = None
    rejectionReason: Optional[str] = None

    @classmethod
    def from_orm_row(cls, row, employee=None, *, duration: float) -> "LeaveRequestOut":
        """`employee` is an Employee row; the person's name lives on its user.

        `duration` is the working days including public holidays and half
        days; callers compute it once via leave_balance.request_durations."""

        return cls(
            id=str(row.id),
            employeeId=row.employee_id,
            employeeName=employee_name(employee),
            jobTitle=getattr(employee, "job_title", None),
            type=LEAVE_TYPE_TO_API.get(row.type_conge, "Annual Leave"),
            dates=format_date_range(row.date_debut, row.date_fin),
            startDate=row.date_debut,
            endDate=row.date_fin,
            startHalf=row.start_half,
            endHalf=row.end_half,
            duration=duration,
            status=LEAVE_STATUS_TO_API.get(row.statut, "Pending"),
            reason=row.motif or None,
            rejectionReason=row.commentaire_validation or None,
        )

class PublicHolidayOut(BaseModel):
    id: int
    day: date
    labelFr: str
    labelEn: str


class PublicHolidayCreate(BaseModel):
    day: date
    labelFr: str
    labelEn: str

    @model_validator(mode="after")
    def _labels_not_empty(self) -> "PublicHolidayCreate":
        if not self.labelFr.strip():
            raise ValueError("labelFr cannot be empty")
        if not self.labelEn.strip():
            raise ValueError("labelEn cannot be empty")
        return self


class LeaveSettingsOut(BaseModel):
    workingDays: str


class LeaveSettingsUpdate(BaseModel):
    workingDays: str

    @model_validator(mode="after")
    def _valid_week(self) -> "LeaveSettingsUpdate":
        if self.workingDays not in ("MON_FRI", "MON_SAT"):
            raise ValueError("workingDays must be MON_FRI or MON_SAT")
        return self


# --- Payslips ---------------------------------------------------------------

class PayslipOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    employeeId: Optional[int] = None
    # Whose payslip it is (#144): the payroll table lists every employee's.
    employeeName: str = ""
    period: str
    grossPay: float
    netPay: float
    issuedOn: Optional[str] = None
    pdfUrl: Optional[str] = None

    @classmethod
    def from_orm_row(cls, row) -> "PayslipOut":
        issued: Optional[datetime] = row.date_emission
        return cls(
            id=str(row.id),
            employeeId=row.employee_id,
            employeeName=employee_name(row.employee),
            period=format_month(row.periode),
            grossPay=float(row.montant_brut or 0),
            netPay=float(row.montant_net or 0),
            issuedOn=format_date(issued),
            pdfUrl=row.fichier_pdf,
        )


# --- Invoices ---------------------------------------------------------------

# The commercial state, as the UI labels it.
INVOICE_STATUS_TO_API = {
    "brouillon": "Draft",
    "envoyee": "Sent",
    "payee": "Paid",
    "en_retard": "Overdue",
    "annulee": "Cancelled",
}

# The accountant's workflow state (#41) - a separate axis, not an alternative
# spelling of the above. An invoice is routinely "Paid" and "Pending" at once:
# the client has paid, nobody has booked it yet.
INVOICE_PROCESSING_STATUS_TO_API = {
    "pending": "Pending",
    "processed": "Processed",
    "completed": "Completed",
    "archived": "Archived",
}

# The accountant's verification before sending (#118) - a third axis.
INVOICE_REVIEW_STATUS_TO_API = {
    "not_submitted": "Not submitted",
    "submitted": "Submitted",
    "approved": "Approved",
    "rejected": "Rejected",
}


class InvoiceReviewOut(BaseModel):
    """One submission or decision in an invoice's verification (#118)."""

    action: str
    actor: str
    comment: str
    at: str


class InvoiceItemOut(BaseModel):
    description: str
    qty: float
    price: float
    total: float
    # The VAT rate, so a draft can be edited without losing it (#125).
    vatRate: float
    # Optional, printed on the PDF under the description and the quantity (#194).
    detail: str | None = None
    unit: str | None = None


class InvoiceOut(BaseModel):
    """An invoice as the UI reads it (#37 Option C, updated for #40 and #41).

    The translation layer between the ORM and the API lives here on purpose:
    the columns are French and snake_case because the business is, while the
    UI contract is English and camelCase. Keeping the seam explicit means
    renaming a column does not break the frontend, and the frontend never has
    to know that `statut` and `processing_status` are different axes.

    `counterparty` replaced `client`, because an invoice now has one or the
    other depending on its direction (#40). A supplier bill rendered through
    the old field read "Unknown".
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    # The legal number; None for an outgoing draft until the accountant
    # approves it (#118). `reference` is what to show either way.
    numero: Optional[str] = None
    reference: str
    direction: str
    # Whoever is on the other side: the client we billed, or the supplier who
    # billed us. Which it is follows from `direction`.
    counterparty: str
    counterpartyInitials: str
    # Their contact details as stored, '' when not given (#86 made them NOT
    # NULL). The invoice detail showed an invented address instead (#127).
    counterpartyEmail: str = ""
    counterpartyAddress: str = ""
    # The supplier's own number, on an incoming invoice only. Never merged with
    # `numero`, which is always ours.
    supplierReference: Optional[str] = None
    amountHT: float
    amountTTC: float
    # The stamp duty (#189), and what the client pays: amountTTC + stampDuty.
    stampDuty: float = 0
    amountDue: float = 0
    # The invoice's currency, and whether it is an export of services (#195).
    currency: str = "TND"
    export: bool = False
    dateIssued: str
    dueDate: str
    # The due date as YYYY-MM-DD, for a date input; `dueDate` is for display.
    dueDateIso: Optional[str] = None
    # The issue date as YYYY-MM-DD: the earliest a payment can be dated (#126).
    dateIssuedIso: Optional[str] = None
    # Set once paid (#126), for display like dateIssued.
    paidOn: Optional[str] = None
    # Set once cancelled (#126): when, and the admin's reason.
    cancelledAt: Optional[str] = None
    cancellationReason: Optional[str] = None
    # The commercial state the counterparty sees.
    status: str
    # The accountant's workflow state - a separate axis, not a spelling of the
    # line above. An invoice is routinely "Paid" and "Pending" at once.
    processingStatus: str
    # The accountant's verification before sending (#118), and its history,
    # oldest first: the last rejection's comment is what the admin corrects.
    reviewStatus: str = "Not submitted"
    reviews: list[InvoiceReviewOut] = Field(default_factory=list)
    items: list[InvoiceItemOut] = Field(default_factory=list)
    hasOpenFlag: bool = False

    @classmethod
    def from_orm_row(cls, row) -> "InvoiceOut":
        direction = getattr(row.direction, "value", row.direction) or "outgoing"
        party = row.supplier if direction == "incoming" else row.client
        name = getattr(party, "nom", None) or "Unknown"
        initials = "".join(w[0] for w in name.split()[:2]).upper() or "?"
        # Overdue is derived from the due date, never stored (#117).
        shown = row.displayed_status() if hasattr(row, "displayed_status") else row.statut
        statut = getattr(shown, "value", shown) or "envoyee"
        processing = getattr(row.processing_status, "value", row.processing_status) or "pending"
        review = getattr(row.review_status, "value", row.review_status) or "not_submitted"
        return cls(
            id=str(row.id),
            numero=row.numero,
            reference=row.numero or f"BR-{row.id:04d}",
            reviewStatus=INVOICE_REVIEW_STATUS_TO_API.get(review, "Not submitted"),
            reviews=[
                InvoiceReviewOut(
                    action=getattr(r.action, "value", r.action),
                    actor=(f"{r.actor.firstName or ''} {r.actor.lastName or ''}".strip()
                           if r.actor else "") or (r.actor_id or ""),
                    comment=r.comment or "",
                    at=r.created_at.isoformat() if r.created_at else "",
                )
                for r in (row.reviews or [])
            ],
            hasOpenFlag=any(f.handled_at is None for f in row.flags),
            direction=direction,
            counterparty=name,
            counterpartyInitials=initials,
            counterpartyEmail=getattr(party, "email", None) or "",
            counterpartyAddress=getattr(party, "adresse", None) or "",
            supplierReference=row.supplier_reference,
            amountHT=float(row.montant_ht or Decimal(0)),
            amountTTC=float(row.montant_ttc or Decimal(0)),
            stampDuty=float(getattr(row, "droit_timbre", None) or Decimal(0)),
            amountDue=float((row.montant_ttc or Decimal(0)) + (getattr(row, "droit_timbre", None) or Decimal(0))),
            currency=getattr(row, "devise", None) or "TND",
            export=bool(getattr(row, "export", False)),
            # In the request's language (#135); the ISO forms below are for inputs.
            dateIssued=format_date(row.date_emission) or "-",
            dueDate=format_date(row.date_echeance) or "-",
            dueDateIso=row.date_echeance.isoformat() if row.date_echeance else None,
            dateIssuedIso=row.date_emission.isoformat() if row.date_emission else None,
            paidOn=format_date(row.paid_on),
            cancelledAt=row.cancelled_at.isoformat() if row.cancelled_at else None,
            cancellationReason=row.cancellation_reason,
            status=INVOICE_STATUS_TO_API.get(statut, "Sent"),
            processingStatus=INVOICE_PROCESSING_STATUS_TO_API.get(processing, "Pending"),
            items=[
                InvoiceItemOut(
                    description=i.designation,
                    qty=float(i.quantite or 0),
                    price=float(i.prix_unitaire or 0),
                    total=float((i.quantite or 0) * (i.prix_unitaire or 0)),
                    vatRate=float(i.taux_tva if i.taux_tva is not None else 0),
                    detail=i.detail,
                    unit=i.unite,
                )
                for i in row.items
            ],
        )


# --- Employees and users ----------------------------------------------------

class EmployeeOut(BaseModel):
    """An employee, with the name carried by their login account.

    The two are separate records since #60: `employees` holds the employment
    terms, `users` the login. The UI shows one person, so this joins them back
    together for display rather than making the frontend do it.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    userId: str
    name: str
    email: str
    jobTitle: Optional[str] = None
    role: str
    hiredOn: date
    leftOn: Optional[date] = None
    employmentStatus: str
    annualEntitlementDays: int

    @classmethod
    def from_orm_row(cls, row) -> "EmployeeOut":
        user = row.user
        status = row.employment_status
        return cls(
            id=row.id,
            userId=row.user_id,
            name=f"{user.firstName or ''} {user.lastName or ''}".strip(),
            email=user.email,
            jobTitle=row.job_title,
            role=user.role,
            hiredOn=row.hired_on,
            leftOn=row.left_on,
            employmentStatus=getattr(status, "value", status),
            annualEntitlementDays=row.annual_entitlement_days,
        )


class EmployeeUpdate(BaseModel):
    """Admin edits to an employee's terms. All fields optional — only the
    ones present are applied. `leftOn: null` clears the leaving date.

    `leftOn` must be >= `hiredOn`; the DB CHECK enforces it and the route
    turns a violation into 422 (employee.left_before_hire).
    """
    leftOn: Optional[date] = None
    annualEntitlementDays: Optional[int] = None
    jobTitle: Optional[str] = None

    @model_validator(mode="after")
    def _entitlement_range(self) -> "EmployeeUpdate":
        if self.annualEntitlementDays is not None and not (0 <= self.annualEntitlementDays <= 365):
            raise ValueError("annualEntitlementDays must be between 0 and 365")
        return self


class LeaveMovementOut(BaseModel):
    """One ledger row, for the admin screen's movement history."""
    id: int
    year: int
    type: str                                  # 'paye' — enum value, same as LeaveBalanceOut.type
    kind: str                                  # ACCRUAL / CARRY_OVER / ADJUSTMENT
    days: float
    effectiveDate: date
    validUntil: Optional[date] = None
    reason: Optional[str] = None
    createdBy: Optional[str] = None
    createdAt: datetime

    @classmethod
    def from_orm_row(cls, row) -> "LeaveMovementOut":
        return cls(
            id=row.id,
            year=row.year,
            type=row.type_conge.value if hasattr(row.type_conge, "value") else str(row.type_conge),
            kind=row.kind,
            days=float(row.days),
            effectiveDate=row.effective_date,
            validUntil=row.valid_until,
            reason=row.reason,
            createdBy=row.created_by,
            createdAt=row.created_at,
        )


class LeaveMovementCreate(BaseModel):
    """Admin creates a manual ADJUSTMENT. ACCRUAL and CARRY_OVER are
    system-managed — this endpoint only records ADJUSTMENTs."""
    year: int = Field(ge=2000, le=2100)
    days: float
    reason: str
    effectiveDate: Optional[date] = None


class UserOut(BaseModel):
    """A login account.

    hashedPassword and token_version are deliberately absent; reset and
    activation tokens live in account_tokens, never on the user (#62).
    The audit found the removed GET /api/data returning whole user rows, hashes
    included, to any authenticated caller; an explicit output schema is what
    stops that happening again by accident.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    firstName: Optional[str] = None
    lastName: Optional[str] = None
    role: str
    department: Optional[str] = None
    avatarUrl: Optional[str] = None
    isActive: bool
    isVerified: bool
    createdAt: Optional[str] = None
    # The account's language, "fr" or "en" (#135).
    locale: str = "fr"

    @classmethod
    def from_orm_row(cls, row) -> "UserOut":
        return cls(
            id=row.id,
            email=row.email,
            firstName=row.firstName,
            lastName=row.lastName,
            role=row.role,
            department=row.department,
            avatarUrl=row.avatarUrl,
            isActive=bool(row.isActive),
            isVerified=bool(row.isVerified),
            createdAt=row.createdAt.isoformat() if row.createdAt else None,
            locale=getattr(row, "locale", None) or "fr",
        )


# --- Small responses (#77) ---------------------------------------------------
# Every JSON route declares a response model, so what leaves the API is an
# allowlist: a field reaches the client only if it is named here.
# tests/test_responses.py fails for a route that declares none.

class LoginOut(BaseModel):
    """A session, or the next step of the sign-in (#44).

    With no second factor: access_token and user. With one: mfaRequired and a
    short-lived challengeToken for /api/mfa/verify, and nothing else. For a
    role that must enrol first: mfaEnrolmentRequired and an enrolToken for
    /api/mfa/enrol/*. The two tokens are never accepted as a session.
    """
    access_token: Optional[str] = None
    # The OAuth 2 token type, always "bearer".
    token_type: str = "bearer"
    user: Optional[UserOut] = None
    mfaRequired: bool = False
    challengeToken: Optional[str] = None
    mfaEnrolmentRequired: bool = False
    enrolToken: Optional[str] = None


class UserCreatedOut(BaseModel):
    """POST /api/users (#62). No password: the owner sets one through the link."""
    id: str
    email: str
    activationEmailSent: bool


class ActivationSentOut(BaseModel):
    id: str
    activationEmailSent: bool


class MessageOut(BaseModel):
    message: str


class HealthOut(BaseModel):
    """GET /api/health (#185): "ok", or "unavailable" with a 503."""
    status: str


class NotificationsUpdatedOut(BaseModel):
    updated: int


class NotificationsDismissedOut(BaseModel):
    dismissed: int

# --- Leave Balances (#121) --------------------------------------------------

class LeaveBalanceOut(BaseModel):
    """The calculated balance for one leave type."""
    type: str
    entitlement: float = 0.0
    approvedDays: float = 0.0
    pendingDays: float = 0.0
    availableDays: float = 0.0
    carriedDays: Optional[float] = None
    expiredDays: Optional[float] = None


class LeaveBalancesOut(BaseModel):
    """The list of all leave balances for a given year."""
    year: int
    balances: list[LeaveBalanceOut]

class LeavePreviewOut(BaseModel):
    """The working days a leave request would take, for the preview endpoint."""
    days: float
