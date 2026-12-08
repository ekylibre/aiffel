"""Outils Fourmy de l'agent : lecture de la ferme (parcelles, interventions, stocks…), T2.

Un outil ``fourmy_<nom>`` par outil de **lecture** de l'instantané
``connectors/fourmy/tool_schemas.json``, proposé seulement :

- si la ferme a une connexion Fourmy active ;
- si Fourmy expose cet outil à la clé de la ferme (modules ouverts dans *Accès externes*).

``fermes`` ne sert qu'au raccordement (une clé n'ouvre qu'une ferme). Les propositions
(``proposer_intervention``, ``etat_propositions``) arrivent avec le dépôt direct (lot F3, ADR-12).
"""

from __future__ import annotations

from typing import Any, Final

from aiffel.connectors.fourmy.client import TOOL_SCHEMAS, FourmyAuthError, FourmyError
from aiffel.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec

PREFIX = "fourmy_"
SOURCE = "Fourmy"
# Outils de lecture proposés à l'agent ; les autres arrivent avec les propositions (F3).
NOT_EXPOSED: Final = frozenset({"fermes", "etat_propositions"})
FOURMY_REFUSED = (
    "La clé Fourmy a été refusée : la connexion est à refaire. N'appelle plus Fourmy pendant ce "
    "tour ; réponds sans inventer de données de la ferme."
)


def _handler(remote_name: str) -> Any:
    async def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
        if ctx.fourmy is None or ctx.fourmy_refused:
            raise ToolFailure("Fourmy n'est pas disponible pour ce tour.")
        try:
            data = await ctx.fourmy.call(remote_name, args)
        except FourmyAuthError:
            ctx.fourmy_refused = True
            raise ToolFailure(FOURMY_REFUSED) from None
        except FourmyError as exc:
            raise ToolFailure(f"Fourmy : {exc}") from None
        return ToolOutput(data, SOURCE)

    return handler


def fourmy_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name=f"{PREFIX}{name}",
            description=spec["description"],
            input_schema=spec["input_schema"],
            handler=_handler(name),
            requires="fourmy",
            domain=name,
        )
        for name, spec in sorted(TOOL_SCHEMAS.items())
        if spec.get("read_only") and name not in NOT_EXPOSED
    ]
