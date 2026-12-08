"""Banc de Duke (F4) : questions types posées au vrai moteur d'agent, sur un faux Fourmy.

Chaque cas de ``golden.yaml`` passe par le vrai orchestrateur (persona Duke, règles, savoir-faire,
passerelle d'outils, outils ``fourmy_*`` du cœur). La ferme d'évaluation (« GAEC des Essais »,
fictive) est servie par :class:`EvalFourmy`, qui répond comme Fourmy à chaque outil de
l'instantané ; une proposition déposée reste dans le faux : rien ne part nulle part.

Le score ne porte que sur les outils appelés (comme le golden de la démo) ; la qualité des
réponses se juge en relisant le rapport. Lancer : ``uv run python -m tests.eval.run_golden``.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from aiffel.connectors.fourmy.client import TOOL_SCHEMAS, FourmyError
from aiffel.orchestrator.agent import Orchestrator
from aiffel.tools.registry import ToolContext
from tests.eval.common import RecordingGateway, cost

GOLDEN = Path(__file__).with_name("golden.yaml")
TODAY = date(2026, 6, 15)
FARM_NAME = "GAEC des Essais"
# Outils qui ne lisent aucune donnée : ils ne comptent pas pour « none ».
NEUTRAL = ("load_skill", "calc_")


@dataclass
class Case:
    id: str
    text: str
    any: list[str] = field(default_factory=list)
    forbid: list[str] = field(default_factory=list)
    none: bool = False


def load_cases(path: Path = GOLDEN) -> list[Case]:
    return [Case(**item) for item in yaml.safe_load(path.read_text(encoding="utf-8"))]


def judge(case: Case, tools: list[str]) -> tuple[bool, str]:
    data = [t for t in tools if not t.startswith(NEUTRAL)]
    if case.forbid and (hit := [t for t in tools if t in case.forbid]):
        return False, f"outil interdit : {', '.join(hit)}"
    if case.any and not set(case.any) & set(tools):
        return False, f"attendu l'un de : {', '.join(case.any)}"
    if case.none and data:
        return False, f"aucun outil de données attendu : {', '.join(data)}"
    return True, "ok"


# --- Ferme d'évaluation ---

PARCELS = [
    {"id": "p-1", "nom": "Petit champ", "surface_ha": 4.2, "ilot_pac": "12"},
    {"id": "p-2", "nom": "Grand champ", "surface_ha": 18.5, "ilot_pac": "7"},
    {"id": "p-3", "nom": "Bousseau", "surface_ha": 9.0, "ilot_pac": "3"},
]
CROPS = {
    2025: {"Petit champ": "Orge d'hiver", "Grand champ": "Maïs ensilage", "Bousseau": "Blé tendre"},
    2026: {"Petit champ": "Blé tendre", "Grand champ": "Tournesol", "Bousseau": "Colza"},
}
INTERVENTIONS = [
    {
        "id": "i-101",
        "date": "2025-04-20",
        "type": "Fertilisation",
        "parcelles": ["Grand champ"],
        "activite": "Maïs ensilage",
        "intrants": [
            {"produit": "Ammonitrate 27", "quantite": 250, "unite": "kg/ha", "azote_kg_ha": 67.5}
        ],
    },
    {
        "id": "i-102",
        "date": "2025-06-02",
        "type": "Fertilisation",
        "parcelles": ["Grand champ"],
        "activite": "Maïs ensilage",
        "intrants": [{"produit": "Urée 46", "quantite": 100, "unite": "kg/ha", "azote_kg_ha": 46}],
    },
    {
        "id": "i-201",
        "date": "2026-03-28",
        "type": "Pulvérisation",
        "parcelles": ["Petit champ"],
        "activite": "Blé tendre",
        "intrants": [
            {"produit": "Karaté Zéon", "amm": "9800336", "quantite": 0.075, "unite": "L/ha"}
        ],
    },
    {
        "id": "i-202",
        "date": "2026-05-06",
        "type": "Pulvérisation",
        "parcelles": ["Petit champ"],
        "activite": "Blé tendre",
        "intrants": [{"produit": "Prosaro", "amm": "2080114", "quantite": 0.8, "unite": "L/ha"}],
    },
    {
        "id": "i-203",
        "date": "2026-04-18",
        "type": "Semis",
        "parcelles": ["Grand champ"],
        "activite": "Tournesol",
        "intrants": [{"produit": "Tournesol ES Bella", "quantite": 70000, "unite": "graines/ha"}],
    },
]


def _summary(item: dict[str, Any]) -> dict[str, Any]:
    return {k: item[k] for k in ("id", "date", "type", "parcelles", "activite")}


@dataclass
class EvalFourmy:
    """Faux Fourmy de la ferme d'évaluation : mêmes noms d'outils, réponses de forme réaliste."""

    proposals: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "id": "pr-7",
                "etat": "en attente",
                "deposee_le": "2026-06-09T08:12:00+02:00",
                "type": "Semis",
                "date": "2026-06-08",
                "parcelles": ["Bousseau"],
                "decision": None,
            }
        ]
    )
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        if name not in TOOL_SCHEMAS:
            raise FourmyError(f"Outil inconnu : {name}")
        self.calls.append((name, arguments))
        return self._answer(name, arguments)

    def _answer(self, name: str, args: dict[str, Any]) -> Any:
        year = int(args.get("campagne") or TODAY.year)
        crops = CROPS.get(year, CROPS[TODAY.year])
        if name == "parcelles":
            wanted = str(args.get("recherche") or "").lower()
            rows = [p for p in PARCELS if wanted in str(p["nom"]).lower()]
            return {"parcelles": rows, "total": len(rows), "surface_totale_ha": 31.7}
        if name == "fiche_parcelle":
            for p in PARCELS:
                if str(p["nom"]).lower() == str(args.get("parcelle", "")).lower() or p[
                    "id"
                ] == args.get("parcelle"):
                    history = {str(y): c[str(p["nom"])] for y, c in CROPS.items()}
                    return {"parcelle": p, "cultures": history}
            raise FourmyError(f"Parcelle « {args.get('parcelle')} » introuvable.")
        if name == "activites":
            rows = [
                {"activite": crop, "famille": "grandes cultures", "surface_ha": p["surface_ha"]}
                for p in PARCELS
                for parcel, crop in crops.items()
                if parcel == p["nom"]
            ]
            return {"annee": year, "activites": rows}
        if name == "assolement":
            rows = [
                {
                    "activite": crop,
                    "parcelles": [parcel],
                    "surface_ha": next(p["surface_ha"] for p in PARCELS if p["nom"] == parcel),
                }
                for parcel, crop in crops.items()
            ]
            return {"campagne": year, "assolement": rows, "surface_totale_ha": 31.7}
        if name == "interventions_periode":
            rows = INTERVENTIONS
            if du := args.get("du"):
                rows = [i for i in rows if i["date"] >= du]
            if au := args.get("au"):
                rows = [i for i in rows if i["date"] <= au]
            for key in ("parcelle", "activite", "type"):
                if value := str(args.get(key) or "").lower():
                    rows = [i for i in rows if value in str(i.get(key + "s", i.get(key))).lower()]
            return {
                "interventions": [_summary(i) for i in rows],
                "total": len(rows),
                "curseur_suivant": None,
            }
        if name == "detail_intervention":
            for item in INTERVENTIONS:
                if item["id"] == args.get("id"):
                    return {**item, "materiels": ["Pulvérisateur Berthoud 24 m"], "duree_h": 2.5}
            raise FourmyError(
                "Intervention introuvable : donne l'identifiant renvoyé par interventions_periode."
            )
        if name == "interventions_prevues":
            return {
                "interventions": [
                    {
                        "id": "i-301",
                        "date": "2026-07-10",
                        "type": "Récolte",
                        "parcelles": ["Petit champ"],
                        "activite": "Blé tendre",
                    },
                    {
                        "id": "i-302",
                        "date": "2026-07-25",
                        "type": "Déchaumage",
                        "parcelles": ["Petit champ"],
                    },
                ]
            }
        if name == "stock":
            rows = [
                {"nom": "Ammonitrate 27", "famille": "engrais", "quantite": 3.5, "unite": "t"},
                {"nom": "Urée 46", "famille": "engrais", "quantite": 1.2, "unite": "t"},
                {"nom": "Prosaro", "famille": "phyto", "quantite": 15, "unite": "L"},
            ]
            if famille := args.get("famille"):
                rows = [r for r in rows if r["famille"] == famille]
            if wanted := str(args.get("recherche") or "").lower():
                rows = [
                    r
                    for r in rows
                    if wanted in str(r["nom"]).lower() or wanted in str(r["famille"])
                ]
            return {"articles": rows}
        if name == "materiels":
            return {
                "materiels": [
                    {
                        "nom": "Tracteur John Deere 6155R",
                        "prochain_entretien": "2026-07-01",
                        "heures": 4980,
                    },
                    {
                        "nom": "Pulvérisateur Berthoud 24 m",
                        "prochain_entretien": "2026-09-15",
                        "controle_technique": "2027-03-01",
                    },
                ]
            }
        if name == "registre_phyto":
            rows = [
                i
                for i in INTERVENTIONS
                if i["type"] == "Pulvérisation" and i["date"].startswith(str(year))
            ]
            return {"campagne": year, "traitements": rows}
        if name == "controles_certification":
            return {
                "type": args.get("type", "hve"),
                "campagne": year,
                "verdict": "non conforme",
                "sections": [
                    {"section": "Biodiversité", "statut": "ok", "points": 12},
                    {
                        "section": "Stratégie phytosanitaire",
                        "statut": "écart",
                        "ecart": "IFT herbicide 1,9 > 1,6",
                    },
                    {"section": "Fertilisation", "statut": "ok", "points": 10},
                ],
            }
        if name in ("plantations", "receptions", "chai"):
            return {"elements": [], "total": 0}
        if name == "proposer_intervention":
            proposal = {
                "id": f"pr-{len(self.proposals) + 8}",
                "etat": "en attente",
                "type": str(args.get("type", "")).capitalize(),
                "date": str(args.get("debut", ""))[:10],
                "parcelles": args.get("parcelles", []),
                "intrants": args.get("intrants", []),
                "controles": {"niveau": "ok", "alertes": []},
                "message": args.get("message"),
            }
            self.proposals.append(proposal)
            return {"ferme": FARM_NAME, "proposition": proposal}
        if name == "etat_propositions":
            return {
                "propositions": self.proposals,
                "total": len(self.proposals),
                "curseur_suivant": None,
            }
        raise FourmyError(f"Outil non simulé : {name}")


# --- Exécution ---


@dataclass
class Outcome:
    case: Case
    answer: str
    tools: list[str]
    passed: bool
    reason: str
    cost_usd: float = 0.0
    latency_s: float = 0.0


async def run_case(
    orchestrator: Orchestrator, case: Case, *, model: str, lexicon: Any = None
) -> Outcome:
    """Un tour, sur une ferme neuve (pas d'historique, pas de mémoire)."""
    gateway = RecordingGateway(orchestrator.gateway)
    orchestrator.gateway = gateway  # type: ignore[assignment]
    fourmy = EvalFourmy()
    ctx = ToolContext(
        farm_id=uuid.uuid4(),
        farm_name=FARM_NAME,
        role="owner",
        user_id=uuid.uuid4(),
        today=TODAY,
        user_name="Camille",
        lexicon=lexicon,
        skills={name: doc.body for name, doc in orchestrator.runtime.skills.items()},
        fourmy=fourmy,
        fourmy_tools=frozenset(TOOL_SCHEMAS) - {"fermes"},
    )
    provider = orchestrator.provider
    assert provider is not None
    started = time.monotonic()
    try:
        answer, usage = await orchestrator._loop(
            provider, ctx, [{"role": "user", "content": case.text}]
        )
    finally:
        orchestrator.gateway = gateway.gateway
    tools = [name for name, _args, _err in gateway.calls]
    passed, reason = judge(case, tools)
    return Outcome(
        case,
        answer,
        tools,
        passed,
        reason,
        round(cost(model, usage), 5),
        round(time.monotonic() - started, 2),
    )


def report(outcomes: list[Outcome], model: str) -> str:
    passed = sum(o.passed for o in outcomes)
    spent = sum(o.cost_usd for o in outcomes)
    lines = [
        f"# Duke : {len(outcomes)} questions types (faux Fourmy)",
        "",
        f"Modèle : {model} · outils corrects : {passed}/{len(outcomes)} · coût : ${spent:.4f}",
        "",
    ]
    for o in outcomes:
        lines += [
            f"## {'✅' if o.passed else '❌'} {o.case.id}",
            "",
            f"**Question.** {o.case.text}",
            "",
            f"**Outils.** {', '.join(o.tools) or 'aucun'} ({o.reason}) · {o.latency_s:.1f} s · "
            f"${o.cost_usd:.4f}",
            "",
            "**Réponse.**",
            "",
            *(f"> {line}" if line else ">" for line in o.answer.splitlines()),
            "",
        ]
    return "\n".join(lines)
