"""leave accounting part 2a: the movements ledger

Revision ID: 407f140e6885
Revises: ef149207b77e

#254 part 2a. LEAVE_MOVEMENTS replaces LEAVE_ENTITLEMENTS as the source of
truth. The balance is SUM(movements) − approved days. No behaviour change in
this PR: the old read path (annual_entitlement_days on first read) is kept,
just stored as one ACCRUAL row per (employee, year, type_conge).

- Append-only: a BEFORE UPDATE OR DELETE trigger refuses both. Rows are never
  edited; corrections are new ADJUSTMENT rows with a reason.
- One ACCRUAL per (employee, year, type_conge): a partial unique index. Lets
  the auto-insert on first read use ON CONFLICT DO NOTHING without a race.
- Backfill: one ACCRUAL per existing LEAVE_ENTITLEMENTS row, same figure.
  LEAVE_ENTITLEMENTS is kept, read-only, until the ledger is proven.
- RLS: admin reads/writes every row; an employee reads their own; an
  employee may insert an ACCRUAL of their own employee id with the exact
  annual_entitlement_days value (same shape as #121's create_own_year).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "407f140e6885"
down_revision = "ef149207b77e"
branch_labels = None
depends_on = None

ROLE = "nullif(current_setting('app.user_role', true), '')"
OWN_EMPLOYEE = """employee_id IN (
                SELECT id FROM employees
                WHERE user_id = nullif(current_setting('app.user_id', true), '')
            )"""


def upgrade():
    op.create_table(
        "leave_movements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("type_conge", postgresql.ENUM(
            "PAYE", "MALADIE", "SANS_SOLDE", name="leavetype", create_type=False),
            nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("days", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("kind IN ('ACCRUAL', 'CARRY_OVER', 'ADJUSTMENT')",
                           name="ck_leave_movements_kind"),
        sa.CheckConstraint("type_conge = 'PAYE'",
                           name="ck_leave_movements_paid_only"),
        sa.CheckConstraint("days <> 0", name="ck_leave_movements_nonzero"),
        sa.CheckConstraint("kind <> 'ADJUSTMENT' OR reason IS NOT NULL",
                           name="ck_leave_movements_adjustment_reason"),
    )
    op.create_index("ix_leave_movements_employee_year", "leave_movements",
                    ["employee_id", "year"], unique=False)
    # One ACCRUAL per (employee, year, type_conge). The auto-insert on first
    # read uses ON CONFLICT DO NOTHING on this index.
    op.execute("""
        CREATE UNIQUE INDEX uq_leave_movements_accrual
          ON leave_movements (employee_id, year, type_conge)
          WHERE kind = 'ACCRUAL'
    """)

    # Append-only: refuse UPDATE and DELETE at the row level.
    op.execute("""
        CREATE FUNCTION leave_movements_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'leave_movements is append-only (% refused)', TG_OP;
        END;
        $$ LANGUAGE plpgsql
    """)
    op.execute("""
        CREATE TRIGGER leave_movements_no_modify
        BEFORE UPDATE OR DELETE ON leave_movements
        FOR EACH ROW EXECUTE FUNCTION leave_movements_append_only()
    """)

    op.execute("ALTER TABLE leave_movements ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE leave_movements FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY leave_movements_owner_all ON leave_movements
        FOR ALL TO dixpertia_owner USING (true) WITH CHECK (true)
    """)
    op.execute(f"""
        CREATE POLICY leave_movements_read ON leave_movements
        FOR SELECT TO dixpertia_app
        USING ({ROLE} = 'admin' OR {OWN_EMPLOYEE})
    """)
    op.execute(f"""
        CREATE POLICY leave_movements_admin_write ON leave_movements
        FOR ALL TO dixpertia_app
        USING ({ROLE} = 'admin') WITH CHECK ({ROLE} = 'admin')
    """)
    op.execute(f"""
        CREATE POLICY leave_movements_create_own_accrual ON leave_movements
        FOR INSERT TO dixpertia_app
        WITH CHECK (
            kind = 'ACCRUAL'
            AND {OWN_EMPLOYEE}
            AND days = (SELECT annual_entitlement_days FROM employees e WHERE e.id = employee_id)
        )
    """)

    # Backfill: one ACCRUAL movement per existing LEAVE_ENTITLEMENTS row.
    op.execute("""
        INSERT INTO leave_movements
            (employee_id, year, type_conge, kind, days, effective_date, reason)
        SELECT employee_id, year, type_conge, 'ACCRUAL', days,
               make_date(year, 1, 1),
               'migrated from leave_entitlements (#121)'
        FROM leave_entitlements
        ON CONFLICT (employee_id, year, type_conge) WHERE kind = 'ACCRUAL' DO NOTHING
    """)
    # Privilege-level read-only: setup_roles re-grants INSERT/UPDATE on every
    # table, so the dropped policies alone do not enforce this at the privilege
    # level. Revoking here AND in 001-roles-and-grants.sql covers a fresh DB
    # that only runs migrations and a DB where setup_roles is re-applied.
    op.execute("REVOKE INSERT, UPDATE ON leave_entitlements FROM dixpertia_app")

    # leave_entitlements becomes read-only: the ledger is the only write path.
    # Dropping the write policies is what makes this hold — setup_roles.sql
    # re-grants INSERT/UPDATE on every table, but without a policy a
    # dixpertia_app write is refused.
    op.execute("DROP POLICY IF EXISTS leave_entitlements_admin_write ON leave_entitlements")
    op.execute("DROP POLICY IF EXISTS leave_entitlements_create_own_year ON leave_entitlements")


def downgrade():
    # Restore the leave_entitlements write policies from 76f00c250ad1.
    # DROP IF EXISTS first so a DB where upgrade ran before the DROP was
    # added still downgrades cleanly.
    op.execute("DROP POLICY IF EXISTS leave_entitlements_admin_write ON leave_entitlements")
    op.execute("DROP POLICY IF EXISTS leave_entitlements_create_own_year ON leave_entitlements")
    op.execute(f"""
        CREATE POLICY leave_entitlements_admin_write ON leave_entitlements
        FOR ALL TO dixpertia_app
        USING ({ROLE} = 'admin') WITH CHECK ({ROLE} = 'admin')
    """)
    op.execute(f"""
        CREATE POLICY leave_entitlements_create_own_year ON leave_entitlements
        FOR INSERT TO dixpertia_app
        WITH CHECK (
            {OWN_EMPLOYEE}
            AND days = (SELECT annual_entitlement_days FROM employees e WHERE e.id = employee_id)
        )
    """)
    op.execute("GRANT INSERT, UPDATE ON leave_entitlements TO dixpertia_app")
    op.execute("DROP TABLE leave_movements")
    op.execute("DROP FUNCTION leave_movements_append_only()")
