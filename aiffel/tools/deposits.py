"""Liste fermée des dépôts (ADR-12, conception T2 §5.2) : les seules écritures d'Aiffel.

Un dépôt n'est jamais une écriture définitive : c'est une proposition (Fourmy) ou un brouillon
(Lyvre, lot F5) que le responsable valide **dans le logiciel cible**. Le contrôle a lieu deux fois :

- chaque client refuse, avant le réseau, tout outil qui n'est ni une lecture ni un dépôt listé ici ;
- la passerelle refuse au démarrage un outil ``access="propose"`` dont le dépôt n'est pas listé,
  y compris un outil d'extension.

Ajouter un couple ici est une décision d'architecture : il faut un test, et une relecture.
"""

from __future__ import annotations

from typing import Final

DEPOSITS: Final = frozenset(
    {
        ("fourmy", "proposer_intervention"),
        ("lyvre", "create_purchase_draft"),
        ("lyvre", "create_entry_draft"),
        ("lyvre", "create_supplier"),
        ("lyvre", "attach_document"),
        ("lyvre", "upload_file"),  # POST /api/v1/agent/files (pièce jointe d'un brouillon)
    }
)


def deposit_tools(connector: str) -> frozenset[str]:
    """Noms des outils de dépôt d'un connecteur."""
    return frozenset(name for source, name in DEPOSITS if source == connector)
