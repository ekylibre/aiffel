"""Domaines Lyvre lus et écrits (lot F5) : ``connections.scopes`` en ``read:<d>`` / ``write:<d>``

Avant F5, ``scopes`` d'une connexion Lyvre ne gardait que les domaines **lus** (``accounting``…).
Les brouillons demandent aussi les domaines ouverts en écriture : chaque domaine nu devient
``read:<d>``. Les domaines écrits d'une connexion existante ne sont pas connus (ils n'étaient pas
gardés) : l'exploitant les obtient en enregistrant de nouveau sa clé avec /lyvre. Le retour arrière
ne garde que les lectures. Migration de données seulement (aucun changement de schéma).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE aiffel.connections
        SET scopes = ARRAY(SELECT 'read:' || s FROM unnest(scopes) AS s ORDER BY s)::varchar[]
        WHERE connector = 'lyvre'
          AND NOT EXISTS (SELECT 1 FROM unnest(scopes) AS s WHERE s LIKE '%:%')
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE aiffel.connections
        SET scopes = ARRAY(
            SELECT substr(s, 6) FROM unnest(scopes) AS s WHERE s LIKE 'read:%' ORDER BY s
        )::varchar[]
        WHERE connector = 'lyvre'
        """
    )
