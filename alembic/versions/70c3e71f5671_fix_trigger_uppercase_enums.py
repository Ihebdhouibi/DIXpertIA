"""fix_trigger_uppercase_enums

Revision ID: 70c3e71f5671
Revises: 5ca99860484d
Create Date: 2026-12-02 09:26:35.905954

"""
from alembic import op
import sqlalchemy as sa


revision = '70c3e71f5671'
down_revision = '5ca99860484d'
branch_labels = None
depends_on = None

def upgrade():
    op.execute("""
    CREATE OR REPLACE FUNCTION trg_invoice_review_rules() RETURNS TRIGGER AS $$
    BEGIN
        IF OLD.numero IS NOT NULL AND NEW.numero IS DISTINCT FROM OLD.numero THEN
            RAISE EXCEPTION 'Invoice number cannot be changed once assigned.';
        END IF;

        IF OLD.numero IS NOT NULL AND NEW.date_emission IS DISTINCT FROM OLD.date_emission THEN
            RAISE EXCEPTION 'Invoice issue date cannot be changed once the number is assigned.';
        END IF;

        IF NEW.statut = 'ENVOYEE' AND OLD.statut != 'ENVOYEE' AND NEW.numero IS NULL THEN
            RAISE EXCEPTION 'Invoice must have a legal number before being sent.';
        END IF;

        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)

def downgrade():
    pass
