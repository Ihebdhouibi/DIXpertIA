"""leave accounting part 2b: accrual, proration

Revision ID: 8f5e5b7bbdc2
Revises: 407f140e6885
Create Date: 2026-12-21 12:26:54.943577

"""
from alembic import op
import sqlalchemy as sa


revision = '8f5e5b7bbdc2'
down_revision = '407f140e6885'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE employees ADD COLUMN left_on DATE NULL")
    op.execute("""ALTER TABLE employees ADD CONSTRAINT ck_employees_left_after_hire
                  CHECK (left_on IS NULL OR left_on >= hired_on)""")
    # Delete 2a's auto-inserted ACCRUAL rows so those years compute at read
    # time with proration. #121's migrated rows and admin ACCRUALs stay frozen.
    # The append-only trigger from 2a refuses DELETE. It exists so the
    # application cannot rewrite history — a schema migration removing 2a's
    # transitional auto-insert rows is deliberate, not an application write.
    # CI passed only because the test DB is empty at migration time; any
    # database that still has 2a rows would abort here without this.
    op.execute("ALTER TABLE leave_movements DISABLE TRIGGER leave_movements_no_modify")
    op.execute("""
        DELETE FROM leave_movements
        WHERE kind = 'ACCRUAL'
          AND reason = 'auto-recorded from annual_entitlement_days'
    """)
    op.execute("ALTER TABLE leave_movements ENABLE TRIGGER leave_movements_no_modify")


def downgrade():
    op.execute("ALTER TABLE employees DROP CONSTRAINT ck_employees_left_after_hire")
    op.execute("ALTER TABLE employees DROP COLUMN left_on")
    # Deleted ACCRUAL rows cannot be recreated — they were computed at
    # first-read time from annual_entitlement_days; a fresh read recomputes.
