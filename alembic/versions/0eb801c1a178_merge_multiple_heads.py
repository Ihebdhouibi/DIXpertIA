"""merge multiple heads

Revision ID: 0eb801c1a178
Revises: 273787072242, 76f00c250ad1
Create Date: 2026-12-01 16:13:39.508430

"""
from alembic import op
import sqlalchemy as sa


revision = '0eb801c1a178'
down_revision = ('273787072242', '76f00c250ad1')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
