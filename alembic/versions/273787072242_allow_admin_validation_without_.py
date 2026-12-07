"""allow_admin_validation_without_accountant

Revision ID: 273787072242
Revises: 113ec5516048
Create Date: 2026-12-01 15:32:41.616058

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '273787072242'
down_revision = '113ec5516048'
branch_labels = None
depends_on = None


def upgrade():
    # Replace the trigger function to remove the accountant approval requirement,
    # while keeping the legal rules (immutable number, issue date, etc.)
    op.execute("""
    CREATE OR REPLACE FUNCTION trg_invoice_review_rules() RETURNS TRIGGER AS $$
    BEGIN
        -- 1. An invoice number cannot be changed once assigned.
        IF OLD.numero IS NOT NULL AND NEW.numero IS DISTINCT FROM OLD.numero THEN
            RAISE EXCEPTION 'Invoice number cannot be changed once assigned.';
        END IF;

        -- 2. The issue date cannot be changed once the number is assigned.
        IF OLD.numero IS NOT NULL AND NEW.date_emission IS DISTINCT FROM OLD.date_emission THEN
            RAISE EXCEPTION 'Invoice issue date cannot be changed once the number is assigned.';
        END IF;

        -- 3. An invoice must have a legal number before being sent (books start upon sending).
        IF NEW.statut = 'envoyee' AND OLD.statut != 'envoyee' AND NEW.numero IS NULL THEN
            RAISE EXCEPTION 'Invoice must have a legal number before being sent.';
        END IF;

        -- OLD BLOCKING RULE (removed):
        -- IF NEW.numero IS NOT NULL AND OLD.numero IS NULL AND NEW.review_status != 'approved' THEN
        --    RAISE EXCEPTION 'Accountant approval required before numbering.';
        -- END IF;

        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)


def downgrade():
    # Restore the previous rule on rollback.
    op.execute("""
    CREATE OR REPLACE FUNCTION trg_invoice_review_rules() RETURNS TRIGGER AS $$
    BEGIN
        IF OLD.numero IS NOT NULL AND NEW.numero IS DISTINCT FROM OLD.numero THEN
            RAISE EXCEPTION 'Invoice number cannot be changed once assigned.';
        END IF;

        IF OLD.numero IS NOT NULL AND NEW.date_emission IS DISTINCT FROM OLD.date_emission THEN
            RAISE EXCEPTION 'Invoice issue date cannot be changed once the number is assigned.';
        END IF;

        IF NEW.statut = 'envoyee' AND OLD.statut != 'envoyee' AND NEW.numero IS NULL THEN
            RAISE EXCEPTION 'Invoice must have a legal number before being sent.';
        END IF;

        -- Restore the old approval requirement.
        IF NEW.numero IS NOT NULL AND OLD.numero IS NULL AND NEW.review_status != 'approved' THEN
            RAISE EXCEPTION 'Accountant approval required before numbering.';
        END IF;

        RETURN NEW;
    END;
    $$ LANGUAGE plpgsql;
    """)
