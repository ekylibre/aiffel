"""Outils de l'agent : lecture et propositions Fourmy, comptabilité Lyvre, référentiel Lexicon,
Pl@ntNet, calculs, mémoire, savoir-faire.

Toutes les quantités et les sommes passent par des outils déterministes (NF-IAC) : le modèle
choisit quoi calculer, le code calcule.
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from aiffel.connectors.fourmy.client import FourmyError
from aiffel.connectors.lexicon.client import LexiconError
from aiffel.connectors.plantnet.client import NO_RESULT, SOURCE, PlantNetError
from aiffel.tools.fourmy import fourmy_tools
from aiffel.tools.lyvre import lyvre_tools
from aiffel.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec


def _norm(text: str) -> str:
    folded = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in folded if not unicodedata.combining(c))


class NoInput(BaseModel):
    pass


# --- Lexicon (référentiel public, lecture seule) ---

_LEXICON_SCHEMAS: dict[str, dict[str, Any]] = json.loads(
    (
        Path(__file__).resolve().parents[1] / "connectors" / "lexicon" / "tool_schemas.json"
    ).read_text()
)


def _lexicon_handler(remote_name: str) -> Any:
    async def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
        if ctx.lexicon is None:
            raise ToolFailure("Lexicon n'est pas disponible.")
        try:
            data = await ctx.lexicon.call(remote_name, args)
        except LexiconError as exc:
            raise ToolFailure(str(exc)) from None
        return ToolOutput(
            data,
            "Lexicon (OSFarm)",
            licence="Licence de chaque jeu indiquée par la source ; citer le fournisseur.",
        )

    return handler


def lexicon_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            name=f"lexicon_{name}",
            description=spec["description"],
            input_schema=spec["input_schema"],
            handler=_lexicon_handler(name),
            requires="lexicon",
        )
        for name, spec in _LEXICON_SCHEMAS.items()
    ]


# --- Pl@ntNet : identification à partir des photos du message ---


async def _plantnet(ctx: ToolContext, method: str) -> ToolOutput:
    if ctx.plantnet is None or not ctx.photos:
        raise ToolFailure("Aucune photo dans ce message.")
    try:
        matches = await getattr(ctx.plantnet, method)(ctx.photos)
    except PlantNetError as exc:
        raise ToolFailure(str(exc)) from None
    data: dict[str, Any] = {"photos": len(ctx.photos), "resultats": [m.as_dict() for m in matches]}
    if not matches:
        data["message"] = NO_RESULT
    return ToolOutput(data, SOURCE, licence="Citer Pl@ntNet comme source de l'identification.")


async def _plantnet_disease(ctx: ToolContext, _args: NoInput) -> ToolOutput:
    return await _plantnet(ctx, "identify_disease")


async def _plantnet_species(ctx: ToolContext, _args: NoInput) -> ToolOutput:
    return await _plantnet(ctx, "identify_species")


def plantnet_tools() -> list[ToolSpec]:
    return [
        ToolSpec(
            "plantnet_identifier_maladie",
            "Identifie les maladies, ravageurs ou carences visibles sur la photo jointe au "
            "message (Pl@ntNet). Renvoie des hypothèses avec un score de confiance (0 à 1).",
            _plantnet_disease,
            NoInput,
            requires="plantnet",
        ),
        ToolSpec(
            "plantnet_identifier_espece",
            "Identifie l'espèce végétale de la photo jointe au message (culture, adventice, "
            "plante de bordure) avec Pl@ntNet. Renvoie des hypothèses avec un score (0 à 1).",
            _plantnet_species,
            NoInput,
            requires="plantnet",
        ),
    ]


# --- Calculs déterministes ---

_FACTORS = {
    "mass": {"g": 0.001, "kg": 1.0, "q": 100.0, "t": 1000.0},
    "volume": {"ml": 0.001, "l": 1.0, "hl": 100.0, "m3": 1000.0},
    "area": {"m2": 0.0001, "a": 0.01, "ha": 1.0},
}
Unit = Literal["g", "kg", "q", "t", "ml", "l", "hl", "m3", "m2", "a", "ha"]


def _dimension(unit: str) -> str:
    for dim, units in _FACTORS.items():
        if unit in units:
            return dim
    raise ToolFailure(f"Unité inconnue : {unit}")


class ConvertInput(BaseModel):
    value: float
    from_unit: Unit
    to_unit: Unit


async def _convert(_ctx: ToolContext, args: ConvertInput) -> ToolOutput:
    dim = _dimension(args.from_unit)
    if _dimension(args.to_unit) != dim:
        raise ToolFailure("Conversion impossible entre ces deux unités.")
    value = args.value * _FACTORS[dim][args.from_unit] / _FACTORS[dim][args.to_unit]
    return ToolOutput({"value": round(value, 6), "unit": args.to_unit}, "calcul Aiffel")


class Quantity(BaseModel):
    value: float
    unit: Unit


class SumInput(BaseModel):
    quantities: list[Quantity] = Field(..., min_length=1, max_length=500)
    to_unit: Unit


async def _sum(_ctx: ToolContext, args: SumInput) -> ToolOutput:
    dim = _dimension(args.to_unit)
    total = 0.0
    for q in args.quantities:
        if _dimension(q.unit) != dim:
            raise ToolFailure("Les quantités n'ont pas toutes la même dimension.")
        total += q.value * _FACTORS[dim][q.unit]
    total /= _FACTORS[dim][args.to_unit]
    return ToolOutput(
        {"total": round(total, 6), "unit": args.to_unit, "count": len(args.quantities)},
        "calcul Aiffel",
    )


class DoseInput(BaseModel):
    quantity: float = Field(..., ge=0)
    unit: Unit = Field(..., description="Unité de la quantité totale (kg, l…)")
    area_ha: float = Field(..., gt=0, description="Surface traitée en hectares")


async def _dose(_ctx: ToolContext, args: DoseInput) -> ToolOutput:
    if _dimension(args.unit) == "area":
        raise ToolFailure("La quantité doit être une masse ou un volume.")
    return ToolOutput(
        {"dose": round(args.quantity / args.area_ha, 6), "unit": f"{args.unit}/ha"}, "calcul Aiffel"
    )


# --- Mémoire de la ferme (F-MEM) : proposée par l'agent, confirmée par l'utilisateur ---


class AliasInput(BaseModel):
    nom_usuel: str = Field(
        ...,
        min_length=2,
        max_length=60,
        description="Nom employé par l'utilisateur (« les Grands Champs »)",
    )
    parcelle: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Nom exact de la parcelle dans Fourmy (voir fourmy_parcelles)",
    )


async def _fourmy_parcel(ctx: ToolContext, raw: str, wanted: str) -> str:
    """Nom exact d'une parcelle de Fourmy (recherche côté Fourmy, puis égalité stricte)."""
    if ctx.fourmy is None or ctx.fourmy_refused:
        raise ToolFailure("Fourmy n'est pas disponible pour ce tour.")
    try:
        data = await ctx.fourmy.call("parcelles", {"recherche": raw})
    except FourmyError as exc:
        raise ToolFailure(f"Fourmy : {exc}") from None
    rows = data.get("parcelles") if isinstance(data, dict) else None
    for row in rows if isinstance(rows, list) else []:
        name = str(row.get("nom") or "") if isinstance(row, dict) else ""
        if name and _norm(name) == wanted:
            return name
    raise ToolFailure("Parcelle introuvable dans Fourmy : vérifiez-la avec fourmy_parcelles.")


async def _propose_alias(ctx: ToolContext, args: AliasInput) -> ToolOutput:
    if ctx.memory is None:
        raise ToolFailure("La mémoire de la ferme n'est pas activée.")
    wanted = _norm(args.parcelle.strip())
    target = await _fourmy_parcel(ctx, args.parcelle.strip(), wanted)
    proposal = await ctx.memory.propose_alias(ctx.farm_id, args.nom_usuel, target)
    if proposal is None:
        return ToolOutput({"statut": "déjà retenu"}, "Aiffel (mémoire)")
    ctx.memory_proposals.append(proposal)
    return ToolOutput(
        {
            "statut": "proposition affichée à l'utilisateur avec des boutons ; rien n'est retenu "
            "tant qu'il ne l'a pas confirmée",
            "nom_usuel": proposal.alias,
            "parcelle": proposal.target,
        },
        "Aiffel (mémoire)",
    )


# --- Savoir-faire (ECC) ---


class SkillInput(BaseModel):
    name: str


async def _load_skill(ctx: ToolContext, args: SkillInput) -> ToolOutput:
    body = ctx.skills.get(args.name)
    if body is None:
        raise ToolFailure(
            f"Savoir-faire inconnu : {args.name}. Disponibles : {', '.join(ctx.skills)}"
        )
    return ToolOutput({"skill": args.name, "instructions": body}, "Aiffel (savoir-faire)")


def phase1_tools() -> list[ToolSpec]:
    return [
        *fourmy_tools(),
        *lexicon_tools(),
        *lyvre_tools(),
        *plantnet_tools(),
        ToolSpec(
            "calc_conversion",
            "Convertit une quantité (masse, volume, surface).",
            _convert,
            ConvertInput,
        ),
        ToolSpec("calc_somme", "Additionne des quantités de même dimension.", _sum, SumInput),
        ToolSpec(
            "calc_dose_par_hectare", "Dose par hectare = quantité / surface.", _dose, DoseInput
        ),
        ToolSpec(
            "memoire_proposer_alias",
            "Propose de retenir qu'un nom usuel de l'utilisateur désigne une parcelle de la ferme. "
            "Ne retient rien : l'utilisateur confirme avec un bouton.",
            _propose_alias,
            AliasInput,
            access="local",
            requires="fourmy",
        ),
        ToolSpec(
            "load_skill", "Charge les instructions d'un savoir-faire.", _load_skill, SkillInput
        ),
    ]
