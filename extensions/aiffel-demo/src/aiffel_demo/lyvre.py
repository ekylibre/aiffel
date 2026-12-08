"""Outils Lyvre de Duke : la comptabilité de la ferme de démo, en lecture, pour tous les visiteurs.

Dans le cœur, les outils ``lyvre_<nom>`` sont réservés aux exploitants et passent par la connexion
Lyvre de la ferme. Les visiteurs de la démo sont salariés : l'extension déclare les **mêmes noms**
(le savoir-faire ``consulter-compta`` les cite), ouverts à tous les rôles, avec la clé de service
de la démo. Ajoutés après ceux du cœur, ils les remplacent dans la passerelle d'outils. Seules les
lectures sont reprises : la démo ne dépose aucun brouillon (les outils de brouillon du cœur
exigent un domaine ouvert en écriture, que la ferme de démo n'a pas).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from aiffel.connectors.lyvre.client import READ_TOOLS, TOOL_SCHEMAS, LyvreAuthError, LyvreError
from aiffel.tools.lyvre import PREFIX, _source
from aiffel.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec

LyvreCaller = Callable[[str, dict[str, Any]], Awaitable[Any]]
DemoFarm = Callable[[], Awaitable[uuid.UUID | None]]
ALL_ROLES = frozenset({"owner", "worker"})


def _handler(remote: str, domain: str, call: LyvreCaller, demo_farm: DemoFarm) -> Any:
    async def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
        if ctx.farm_id != await demo_farm():
            raise ToolFailure("La comptabilité n'est raccordée qu'à la ferme de démonstration.")
        try:
            data = await call(remote, args)
        except LyvreAuthError:
            raise ToolFailure("Lyvre de démonstration indisponible pour le moment.") from None
        except LyvreError as exc:
            raise ToolFailure(str(exc)) from None
        return ToolOutput(data, f"{_source(domain)}, démo GAEC JOULIN")

    return handler


def lyvre_demo_tools(call: LyvreCaller, demo_farm: DemoFarm) -> list[ToolSpec]:
    return [
        ToolSpec(
            name=f"{PREFIX}{name}",
            description=f"Lyvre (comptabilité) — {spec['title']} : {spec['description']}",
            input_schema=spec["input_schema"],
            handler=_handler(name, spec["domain"], call, demo_farm),
            roles=ALL_ROLES,
        )
        for name, spec in sorted(TOOL_SCHEMAS.items())
        # Lecture seulement : la démo n'a aucun brouillon (clé d'expert-comptable, visiteurs).
        if name in READ_TOOLS
    ]
