"""Invitations : ferme d'un code à usage unique (``purpose = 'invite'``, T2 lot F2)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # L'exploitant invite un salarié avec /inviter : le code porte la ferme qu'il ouvre. Les autres
    # objets (appairage, clés) n'en ont pas besoin : la colonne reste vide pour eux.
    op.add_column(
        "pairing_codes",
        sa.Column(
            "farm_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "aiffel.farms.id",
                ondelete="CASCADE",
                name=op.f("fk_pairing_codes_farm_id_farms"),
            ),
            nullable=True,
        ),
        schema="aiffel",
    )


def downgrade() -> None:
    op.drop_column("pairing_codes", "farm_id", schema="aiffel")
