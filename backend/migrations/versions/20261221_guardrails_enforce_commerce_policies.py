"""Persist cart constraints, initial approvals and dish policy revisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261221_guardrails"
down_revision = "20261221_commerce"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "carts",
        sa.Column("policy_constraints", postgresql.JSONB(), server_default="{}", nullable=False),
    )
    op.add_column("carts", sa.Column("budget_revision", postgresql.JSONB(), nullable=True))
    op.add_column(
        "order_confirmations", sa.Column("initial_confirmed_at", sa.DateTime(timezone=True))
    )
    op.add_column("order_confirmations", sa.Column("warning_digest", sa.LargeBinary(32)))
    op.create_check_constraint(
        "ck_order_confirmations_warning",
        "order_confirmations",
        "(warning_digest IS NULL) = (initial_confirmed_at IS NULL) "
        "AND (warning_digest IS NULL OR octet_length(warning_digest) = 32)",
    )
    op.add_column("orders", sa.Column("budget_comparison", sa.String(5)))
    op.create_check_constraint(
        "ck_orders_budget_comparison",
        "orders",
        "budget_comparison IS NULL OR (budget_paise IS NOT NULL AND "
        "(budget_comparison = 'up_to' OR "
        "(budget_comparison = 'under' AND total_paise < budget_paise)))",
    )
    op.execute("""
        CREATE TRIGGER orders_immutable_budget_comparison BEFORE UPDATE OF budget_comparison
            ON orders FOR EACH ROW EXECUTE FUNCTION protect_order_snapshot();
    """)
    op.add_column(
        "dishes", sa.Column("is_available", sa.Boolean(), server_default=sa.true(), nullable=False)
    )
    op.add_column(
        "dishes", sa.Column("policy_version", sa.BigInteger(), server_default="0", nullable=False)
    )
    op.add_column(
        "restaurants",
        sa.Column("policy_version", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.execute("""
        CREATE FUNCTION advance_restaurant_policy_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF ROW(NEW.source_is_open, NEW.opens_at, NEW.closes_at, NEW.city) IS DISTINCT FROM
               ROW(OLD.source_is_open, OLD.opens_at, OLD.closes_at, OLD.city) THEN
                NEW.policy_version := OLD.policy_version + 1;
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER restaurant_policy_version BEFORE UPDATE ON restaurants
            FOR EACH ROW EXECUTE FUNCTION advance_restaurant_policy_version();
    """)
    op.execute("""
        CREATE FUNCTION advance_dish_policy_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF ROW(NEW.price_paise, NEW.veg_type, NEW.jain_friendly,
                   NEW.allergen_metadata_known, NEW.is_available) IS DISTINCT FROM
               ROW(OLD.price_paise, OLD.veg_type, OLD.jain_friendly,
                   OLD.allergen_metadata_known, OLD.is_available) THEN
                NEW.policy_version := OLD.policy_version + 1;
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER dish_policy_version BEFORE UPDATE ON dishes
            FOR EACH ROW EXECUTE FUNCTION advance_dish_policy_version();
    """)
    op.execute("""
        CREATE FUNCTION advance_dish_allergen_version() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                UPDATE dishes SET policy_version = policy_version + 1 WHERE id = OLD.dish_id;
            END IF;
            IF TG_OP = 'INSERT' THEN
                UPDATE dishes SET policy_version = policy_version + 1 WHERE id = NEW.dish_id;
            ELSIF TG_OP = 'UPDATE' AND NEW.dish_id <> OLD.dish_id THEN
                UPDATE dishes SET policy_version = policy_version + 1 WHERE id = NEW.dish_id;
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER dish_allergen_version AFTER INSERT OR UPDATE OR DELETE ON dish_allergens
            FOR EACH ROW EXECUTE FUNCTION advance_dish_allergen_version();
    """)
    op.execute("""
        UPDATE order_confirmations SET invalidated_at = now()
        WHERE invalidated_at IS NULL AND consumed_at IS NULL AND expires_at > now()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER restaurant_policy_version ON restaurants")
    op.execute("DROP FUNCTION advance_restaurant_policy_version()")
    op.drop_column("restaurants", "policy_version")
    op.execute("DROP TRIGGER dish_allergen_version ON dish_allergens")
    op.execute("DROP FUNCTION advance_dish_allergen_version()")
    op.execute("DROP TRIGGER dish_policy_version ON dishes")
    op.execute("DROP FUNCTION advance_dish_policy_version()")
    op.drop_column("dishes", "policy_version")
    op.drop_column("dishes", "is_available")
    op.drop_constraint("ck_order_confirmations_warning", "order_confirmations", type_="check")
    op.drop_column("order_confirmations", "warning_digest")
    op.drop_column("order_confirmations", "initial_confirmed_at")
    op.execute("DROP TRIGGER orders_immutable_budget_comparison ON orders")
    op.drop_constraint("ck_orders_budget_comparison", "orders", type_="check")
    op.drop_column("orders", "budget_comparison")
    op.drop_column("carts", "budget_revision")
    op.drop_column("carts", "policy_constraints")
