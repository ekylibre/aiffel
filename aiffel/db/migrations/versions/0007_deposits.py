"""Dépôts dans les logiciels cibles (ADR-12) ; retrait de la validation dans Aiffel (ADR-04)

- ``deposits`` : propositions déposées dans Fourmy (brouillons Lyvre au lot F5), suivies par le
  worker jusqu'à la décision du responsable. RLS par ferme ; l'application insère, lit, met à jour
  l'état, et supprime (remise à zéro d'une ferme de démonstration).
- ``pending_actions`` et ``memberships.can_validate`` disparaissent : la validation se fait dans
  le logiciel cible. Aucune ferme réelle n'en a (décision du pivot) ; l'historique reste dans
  ``audit_log``. Le retour arrière recrée le schéma, pas les données.
- ``farms_of_user`` ne renvoie plus ``can_validate`` ; ``farms_with_pending_deposits`` est la
  troisième lecture inter-fermes (elle ne renvoie que des identifiants de fermes).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CURRENT_FARM = "NULLIF(current_setting('aiffel.farm_id', true), '')::uuid"
DEPOSIT_STATUSES = "'pending', 'accepted', 'corrected', 'refused', 'expired', 'unknown'"


def _farms_of_user(with_can_validate: bool) -> None:
    op.execute("DROP FUNCTION IF EXISTS aiffel.farms_of_user(uuid)")
    extra_type = ", can_validate boolean" if with_can_validate else ""
    extra_col = ", m.can_validate" if with_can_validate else ""
    op.execute(
        f"""
        CREATE FUNCTION aiffel.farms_of_user(p_user_id uuid)
        RETURNS TABLE (farm_id uuid, farm_name varchar, role varchar{extra_type})
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = aiffel, pg_temp AS $$
          SELECT m.farm_id, f.name, m.role{extra_col}
          FROM aiffel.memberships m JOIN aiffel.farms f ON f.id = m.farm_id
          WHERE m.user_id = p_user_id
        $$;
        """
    )
    op.execute("REVOKE ALL ON FUNCTION aiffel.farms_of_user(uuid) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION aiffel.farms_of_user(uuid) TO aiffel_app")


def upgrade() -> None:
    op.create_table(
        "deposits",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("farm_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("connector", sa.String(length=20), nullable=False),
        sa.Column("kind", sa.String(length=50), nullable=False),
        sa.Column("external_ref", sa.String(length=100), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"status IN ({DEPOSIT_STATUSES})", name=op.f("ck_deposits_status")),
        sa.ForeignKeyConstraint(
            ["farm_id"],
            ["aiffel.farms.id"],
            name=op.f("fk_deposits_farm_id_farms"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["aiffel.users.id"],
            name=op.f("fk_deposits_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_deposits")),
        sa.UniqueConstraint(
            "farm_id",
            "connector",
            "external_ref",
            name=op.f("uq_deposits_farm_id"),
        ),
        schema="aiffel",
    )
    op.create_index(op.f("ix_deposits_farm_id"), "deposits", ["farm_id"], schema="aiffel")
    op.execute("GRANT SELECT, INSERT, DELETE ON aiffel.deposits TO aiffel_app")
    op.execute(
        "GRANT UPDATE (status, checked_at, notified_at, closed_at) ON aiffel.deposits TO aiffel_app"
    )
    op.execute("ALTER TABLE aiffel.deposits ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY farm_isolation ON aiffel.deposits "
        f"USING (farm_id = {_CURRENT_FARM}) WITH CHECK (farm_id = {_CURRENT_FARM})"
    )
    # Suivi des dépôts (worker) : fermes qui ont des dépôts en attente récents, avant d'ouvrir le
    # contexte de chacune. Ne renvoie que des identifiants.
    op.execute(
        """
        CREATE FUNCTION aiffel.farms_with_pending_deposits(p_connector varchar, p_since timestamptz)
        RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = aiffel, pg_temp
        AS $$
          SELECT DISTINCT farm_id FROM aiffel.deposits
          WHERE connector = p_connector AND status = 'pending' AND created_at >= p_since
        $$;
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION aiffel.farms_with_pending_deposits(varchar, timestamptz) "
        "FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION aiffel.farms_with_pending_deposits(varchar, timestamptz) "
        "TO aiffel_app"
    )

    op.drop_table("pending_actions", schema="aiffel")
    _farms_of_user(with_can_validate=False)
    op.drop_column("memberships", "can_validate", schema="aiffel")


def downgrade() -> None:
    op.add_column(
        "memberships",
        sa.Column("can_validate", sa.Boolean(), server_default="false", nullable=False),
        schema="aiffel",
    )
    _farms_of_user(with_can_validate=True)
    op.create_table(
        "pending_actions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("farm_id", sa.UUID(), nullable=False),
        sa.Column("proposed_by", sa.UUID(), nullable=False),
        sa.Column("validated_by", sa.UUID(), nullable=True),
        sa.Column("connector", sa.String(length=50), nullable=False),
        sa.Column("kind", sa.String(length=50), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column(
            "checks", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="proposed", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("external_ref", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'validated', 'executed', 'failed', 'cancelled', 'expired', "
            "'superseded')",
            name=op.f("ck_pending_actions_status"),
        ),
        sa.ForeignKeyConstraint(
            ["farm_id"],
            ["aiffel.farms.id"],
            name=op.f("fk_pending_actions_farm_id_farms"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["proposed_by"],
            ["aiffel.users.id"],
            name=op.f("fk_pending_actions_proposed_by_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["validated_by"],
            ["aiffel.users.id"],
            name=op.f("fk_pending_actions_validated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pending_actions")),
        schema="aiffel",
    )
    op.create_index(
        op.f("ix_pending_actions_farm_id"), "pending_actions", ["farm_id"], schema="aiffel"
    )
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON aiffel.pending_actions TO aiffel_app")
    op.execute("ALTER TABLE aiffel.pending_actions ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY farm_isolation ON aiffel.pending_actions "
        f"USING (farm_id = {_CURRENT_FARM}) WITH CHECK (farm_id = {_CURRENT_FARM})"
    )
    op.execute("DROP FUNCTION IF EXISTS aiffel.farms_with_pending_deposits(varchar, timestamptz)")
    op.drop_table("deposits", schema="aiffel")
