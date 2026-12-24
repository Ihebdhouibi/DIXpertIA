"""leave accounting part 2c: carry-over

Revision ID: 7ccfc47aeeab
Revises: 8f5e5b7bbdc2

#254 part 2c. A year's leftover becomes a CARRY_OVER row for the next year,
capped at LEAVE_CARRY_OVER_CAP_DAYS (default 12), usable until
LEAVE_CARRY_OVER_EXPIRY_MONTHS (default 3) after Jan 1 of that year.

- valid_until: NULL for ACCRUAL and ADJUSTMENT (never expire), a date for
  CARRY_OVER (balance queries exclude rows past it).
- days <> 0 relaxed for CARRY_OVER: a zero-day row still marks a closed year.
"""
from alembic import op

revision = "7ccfc47aeeab"
down_revision = "8f5e5b7bbdc2"
branch_labels = None
depends_on = None

OWN_EMPLOYEE = """employee_id IN (
                SELECT id FROM employees
                WHERE user_id = nullif(current_setting('app.user_id', true), '')
            )"""


def upgrade():
    op.execute("ALTER TABLE leave_movements ADD COLUMN valid_until DATE NULL")
    op.execute("""ALTER TABLE leave_movements
                  ADD CONSTRAINT ck_leave_movements_valid_until_carry_over
                  CHECK (valid_until IS NULL OR kind = 'CARRY_OVER')""")

    # One CARRY_OVER per (employee, year, type_conge), same as ACCRUAL.
    # Lets _close_year use ON CONFLICT DO NOTHING without a race.
    op.execute("""
        CREATE UNIQUE INDEX uq_leave_movements_carry_over
          ON leave_movements (employee_id, year, type_conge)
          WHERE kind = 'CARRY_OVER'
    """)

    # Relax days <> 0 for CARRY_OVER so a year with no leftover can still be
    # closed (a zero-day row marks it).
    op.execute("ALTER TABLE leave_movements DROP CONSTRAINT ck_leave_movements_nonzero")
    op.execute("""ALTER TABLE leave_movements
                  ADD CONSTRAINT ck_leave_movements_nonzero
                  CHECK (days <> 0 OR kind = 'CARRY_OVER')""")
    # Allow the lazy close path from _close_all_past_years() to insert a
    # CARRY_OVER row for the employee's own employee_id. The amount is
    # computed server-side (from entitlement - approved), and the API
    # exposes no way for an employee to create a CARRY_OVER directly — this
    # policy exists only for the automatic year-end close.
    op.execute(f"""
        CREATE POLICY leave_movements_create_own_carry_over ON leave_movements
        FOR INSERT TO dixpertia_app
        WITH CHECK (
            kind = 'CARRY_OVER'
            AND {OWN_EMPLOYEE}
        )
    """)


def downgrade():
    op.execute("DROP INDEX uq_leave_movements_carry_over")
    op.execute("DROP POLICY IF EXISTS leave_movements_create_own_carry_over ON leave_movements")
    # Zero-day CARRY_OVER rows (closed years with nothing to carry) would
    # break the restored days <> 0 check. The ledger is append-only, so the
    # trigger is disabled for this one cleanup, as in 8f5e5b7bbdc2.
    op.execute("ALTER TABLE leave_movements DISABLE TRIGGER leave_movements_no_modify")
    op.execute("DELETE FROM leave_movements WHERE kind = 'CARRY_OVER' AND days = 0")
    op.execute("ALTER TABLE leave_movements ENABLE TRIGGER leave_movements_no_modify")
    op.execute("ALTER TABLE leave_movements DROP CONSTRAINT ck_leave_movements_nonzero")
    op.execute("""ALTER TABLE leave_movements
                  ADD CONSTRAINT ck_leave_movements_nonzero CHECK (days <> 0)""")
    op.execute("ALTER TABLE leave_movements DROP CONSTRAINT ck_leave_movements_valid_until_carry_over")
    op.execute("ALTER TABLE leave_movements DROP COLUMN valid_until")
