"""add_uppercase_enum_values

Revision ID: 8f72d16928a5
Revises: 70c3e71f5671
Create Date: 2026-12-04 20:23:21.639608

"""
from alembic import op
import sqlalchemy as sa


revision = '8f72d16928a5'
down_revision = '70c3e71f5671'
branch_labels = None
depends_on = None

def upgrade():
  with op.get_context().autocommit_block():
    op.execute("ALTER TYPE invoicereviewstatus ADD VALUE IF NOT EXISTS 'NONE'")
    op.execute("ALTER TYPE invoicereviewstatus ADD VALUE IF NOT EXISTS 'FLAGGED'")
    op.execute("ALTER TYPE invoicereviewstatus ADD VALUE IF NOT EXISTS 'HANDLED'")
    op.execute("ALTER TYPE invoicereviewaction ADD VALUE IF NOT EXISTS 'FLAGGED'")

def downgrade():
    pass
