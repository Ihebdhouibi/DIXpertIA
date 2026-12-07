"""add_review_enum_values

Revision ID: 5ca99860484d
Revises: 0eb801c1a178
Create Date: 2026-12-02 09:24:43.305856

"""
from alembic import op
import sqlalchemy as sa


revision = '5ca99860484d'
down_revision = '0eb801c1a178'
branch_labels = None
depends_on = None

def upgrade():
    op.execute("ALTER TYPE invoicereviewstatus ADD VALUE IF NOT EXISTS 'none'")
    op.execute("ALTER TYPE invoicereviewstatus ADD VALUE IF NOT EXISTS 'flagged'")
    op.execute("ALTER TYPE invoicereviewstatus ADD VALUE IF NOT EXISTS 'handled'")
    op.execute("ALTER TYPE invoicereviewaction ADD VALUE IF NOT EXISTS 'flagged'")

def downgrade():
    pass
