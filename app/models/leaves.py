import enum
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class LeaveType(str, enum.Enum):
    PAYE = "paye"
    MALADIE = "maladie"
    SANS_SOLDE = "sans_solde"


class LeaveStatus(str, enum.Enum):
    EN_ATTENTE = "en_attente"
    APPROUVE = "approuve"
    REFUSE = "refuse"


class LeaveRequest(Base):
    __tablename__ = "leave_requests"

    id = Column(Integer, primary_key=True)
    # RESTRICT: leave history must outlive any attempt to delete the person.
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="RESTRICT"),
                         nullable=False)
    date_debut = Column(Date, nullable=False)
    date_fin = Column(Date, nullable=False)
    type_conge = Column(Enum(LeaveType), default=LeaveType.PAYE)
    motif = Column(Text, default="")
    statut = Column(Enum(LeaveStatus), nullable=False, default=LeaveStatus.EN_ATTENTE,
                    server_default=text("'EN_ATTENTE'"))
    # The approver is a login account (an admin), not an employee record.
    valide_par_id = Column(String, ForeignKey("users.id", ondelete="RESTRICT"))
    commentaire_validation = Column(Text, default="")
    start_half = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    end_half = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    employee = relationship("Employee", back_populates="leave_requests",
                            foreign_keys=[employee_id])
    validated_by = relationship("User", foreign_keys=[valide_par_id])

    __table_args__ = (
        CheckConstraint("date_fin >= date_debut", name="ck_leave_dates"),
        # Self-validation is no longer expressible as a CHECK: employee_id now
        # references employees.id while valide_par_id references users.id, so
        # the two are different key spaces and a row-local comparison is
        # meaningless. Enforced by a trigger instead - see the migration.
        # A decided request must name who decided it.
        CheckConstraint("statut = 'EN_ATTENTE' OR valide_par_id IS NOT NULL",
                        name="ck_leave_decision_has_validator"),
        CheckConstraint("date_debut <> date_fin OR NOT (start_half AND end_half)",
                name="ck_leave_halves"),
        # One employee's leave history - the employee's own list view.
        Index("ix_leave_requests_employee_id", "employee_id"),
        # Not for reads: makes the RESTRICT check on deleting a user an index
        # lookup instead of a full scan.
        Index("ix_leave_requests_valide_par_id", "valide_par_id"),


    )



class LeaveEntitlement(Base):
    """The paid leave an employee has for one year (#121).

    Only `paye` has an entitlement: sick and unpaid leave are counted, not
    capped. The row of a year is created from `Employee.annual_entitlement_days`
    the first time that year's balance is read, then fixed, so a later change
    of `annual_entitlement_days` never rewrites a year already recorded. An
    admin corrects a year by editing its row. See migration 76f00c250ad1.
    """
    __tablename__ = "leave_entitlements"

    id = Column(Integer, primary_key=True)
    # RESTRICT, like leave_requests: leave history outlives the person's deletion.
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False)
    year = Column(Integer, nullable=False)
    type_conge = Column(Enum(LeaveType), nullable=False, default=LeaveType.PAYE)
    # Numeric, for the half days of #254 and a corrected figure such as 10.5.
    days = Column(Numeric(5, 2), nullable=False)

    employee = relationship("Employee")

    __table_args__ = (
        UniqueConstraint("employee_id", "year", "type_conge", name="uq_employee_year_type"),
        CheckConstraint("type_conge = 'PAYE'", name="ck_leave_entitlements_paid_only"),
        CheckConstraint("days >= 0 AND days <= 365", name="ck_leave_entitlements_days"),
        Index("ix_leave_entitlements_employee_id", "employee_id"),
    )


class LeaveMovement(Base):
    """One ledger entry for an employee's paid leave (#254 part 2).

    Rows are append-only: a BEFORE UPDATE OR DELETE trigger refuses both.
    Corrections are new ADJUSTMENT rows with a mandatory reason. The balance
    of a year is SUM(days) − approved leave; the ledger holds ACCRUAL,
    CARRY_OVER and ADJUSTMENT (never TAKEN — days taken stay computed from
    leave_requests, so cancelling or editing a request cannot drift).
    """
    __tablename__ = "leave_movements"

    id = Column(Integer, primary_key=True)
    employee_id = Column(Integer, ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False)
    year = Column(Integer, nullable=False)
    type_conge = Column(Enum(LeaveType), nullable=False, default=LeaveType.PAYE)
    kind = Column(String, nullable=False)                       # ACCRUAL | CARRY_OVER | ADJUSTMENT
    days = Column(Numeric(5, 2), nullable=False)
    effective_date = Column(Date, nullable=False)
    reason = Column(Text, nullable=True)                        # required for ADJUSTMENT
    created_by = Column(String, ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # CARRY_OVER only: the balance excludes a row past this date (expiry,
    # 31 March of the following year by default).
    valid_until = Column(Date, nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('ACCRUAL', 'CARRY_OVER', 'ADJUSTMENT')",
                        name="ck_leave_movements_kind"),
        CheckConstraint("type_conge = 'PAYE'", name="ck_leave_movements_paid_only"),
        CheckConstraint("days <> 0", name="ck_leave_movements_nonzero"),
        CheckConstraint("kind <> 'ADJUSTMENT' OR reason IS NOT NULL",
                        name="ck_leave_movements_adjustment_reason"),
        Index("ix_leave_movements_employee_year", "employee_id", "year"),
        Index(
            "uq_leave_movements_accrual",
            "employee_id", "year", "type_conge",
            unique=True,
            postgresql_where=text("kind = 'ACCRUAL'"),
        ),
        CheckConstraint("days <> 0 OR kind = 'CARRY_OVER'",
                        name="ck_leave_movements_nonzero"),
        CheckConstraint("valid_until IS NULL OR kind = 'CARRY_OVER'",
                        name="ck_leave_movements_valid_until_carry_over"),
        Index(
            "uq_leave_movements_carry_over",
            "employee_id", "year", "type_conge",
            unique=True,
            postgresql_where=text("kind = 'CARRY_OVER'"),
        ),
    )

class PublicHoliday(Base):
    __tablename__ = "public_holidays"
    id = Column(Integer, primary_key=True)
    day = Column(Date, nullable=False, unique=True)
    label_fr = Column(Text, nullable=False)
    label_en = Column(Text, nullable=False)


class LeaveSettings(Base):
    __tablename__ = "leave_settings"
    id = Column(Boolean, primary_key=True, default=True)
    working_days = Column(String, nullable=False, default="MON_FRI")
