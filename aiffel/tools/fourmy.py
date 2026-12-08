"""Outils Fourmy de l'agent : lecture de la ferme (parcelles, interventions, stocks…), T2.

Un outil ``fourmy_<nom>`` par outil de **lecture** de l'instantané
``connectors/fourmy/tool_schemas.json``, proposé seulement :

- si la ferme a une connexion Fourmy active ;
- si Fourmy expose cet outil à la clé de la ferme (modules ouverts dans *Accès externes*).

``fermes`` ne sert qu'au raccordement (une clé n'ouvre qu'une ferme).

``fourmy_proposer_intervention`` **dépose** une proposition (ADR-12) : Fourmy la contrôle, et le
responsable de la ferme l'accepte, la corrige ou la refuse dans Fourmy. Rien n'est enregistré
avant. L'auteur est inscrit par le code dans le mot pour le responsable ; le dépôt est gardé dans
``deposits`` pour que le worker en suive la décision. Aucun nouvel essai automatique : un dépôt
en double serait une seconde proposition (risque R3).
"""

from __future__ import annotations

from typing import Any, Final

import structlog

from aiffel.connectors.fourmy.client import (
    PROPOSE_TOOL,
    TOOL_SCHEMAS,
    FourmyAuthError,
    FourmyError,
)
from aiffel.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec

log = structlog.get_logger()

PREFIX = "fourmy_"
SOURCE = "Fourmy"
# Lecture réservée au raccordement (une clé n'ouvre qu'une ferme).
NOT_EXPOSED: Final = frozenset({"fermes"})
MESSAGE_MAX_CHARS = 2000
SUMMARY_MAX_CHARS = 200
PENDING = "proposée, en attente de la décision du responsable dans Fourmy (rien n'est enregistré)"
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


def _author_message(ctx: ToolContext, note: object) -> str:
    """Mot pour le responsable : l'auteur, fixé par le code, puis la note éventuelle du modèle."""
    author = f"Proposé par {ctx.user_name or 'un membre de la ferme'} via Aiffel"
    text = " ".join(str(note or "").split())
    return f"{author}. {text}"[:MESSAGE_MAX_CHARS] if text else author


def deposit_summary(proposal: dict[str, Any]) -> str:
    """Une ligne produite par le code à partir de la réponse de Fourmy (type, parcelles, date)."""
    kind = str(proposal.get("type") or "Intervention")
    places = proposal.get("parcelles") or proposal.get("contenants") or []
    names = [str(p) for p in places if isinstance(p, str)] if isinstance(places, list) else []
    where = ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
    parts = [kind, where, str(proposal.get("date") or "")]
    line = " — ".join(p for p in parts if p)
    return " ".join(line.split())[:SUMMARY_MAX_CHARS]


async def _propose(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
    if ctx.fourmy is None or ctx.fourmy_refused:
        raise ToolFailure("Fourmy n'est pas disponible pour ce tour.")
    arguments = {**args, "message": _author_message(ctx, args.get("message"))}
    try:
        data = await ctx.fourmy.call(PROPOSE_TOOL, arguments)
    except FourmyAuthError:
        ctx.fourmy_refused = True
        raise ToolFailure(FOURMY_REFUSED) from None
    except FourmyError as exc:
        raise ToolFailure(f"Fourmy : {exc}") from None
    proposal = data.get("proposition") if isinstance(data, dict) else None
    if not isinstance(proposal, dict) or not proposal.get("id"):
        log.warning("deposit.unreadable", connector="fourmy")
        return ToolOutput({"etat": PENDING, "reponse": data}, SOURCE)
    reference = str(proposal["id"])[:100]
    if ctx.deposits is not None:
        try:
            await ctx.deposits.record(
                ctx.farm_id,
                ctx.user_id,
                "fourmy",
                "intervention",
                reference,
                deposit_summary(proposal),
            )
        except Exception as exc:
            # Le dépôt existe dans Fourmy : ne pas faire échouer l'outil (le modèle redéposerait).
            log.error("deposit.record_failed", connector="fourmy", error=type(exc).__name__)
    return ToolOutput(
        {
            "etat": PENDING,
            "reference": reference,
            "controles": proposal.get("controles"),
            "proposition": proposal,
        },
        f"{SOURCE} (proposition n° {reference})",
    )


def fourmy_tools() -> list[ToolSpec]:
    propose = TOOL_SCHEMAS[PROPOSE_TOOL]
    return [
        ToolSpec(
            name=f"{PREFIX}{PROPOSE_TOOL}",
            description=propose["description"],
            input_schema=propose["input_schema"],
            handler=_propose,
            access="propose",
            requires="fourmy",
            domain=PROPOSE_TOOL,
            deposit=("fourmy", PROPOSE_TOOL),
        ),
        *(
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
        ),
    ]
