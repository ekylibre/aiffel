"""Questions types posées à Duke sur l'instance de démo (lot W3.8) et rapport à relire.

Chaque question part d'un nouveau visiteur web (comme la page de la démo), par le vrai
répartiteur : persona, règles, savoir-faire, outils Fourmy et Lyvre, budget. Le tour est
ensuite relu dans le journal de la démo (outils appelés, coût, durée). Le score ne porte que
sur les outils ; la qualité des réponses se juge en relisant le rapport.

Chaque question est un vrai tour payé sur la clé d'IA de la plateforme (compté dans le budget
du jour) et apparaît dans le fil public jusqu'à la remise à zéro de la nuit.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.channels.base import InboundKind, InboundMessage, OutboundMessage
from aiffel.db.session import global_session
from aiffel.extensions import Dispatch

GOLDEN = Path(__file__).with_name("golden.yaml")
# Outils qui ne lisent aucune donnée : ils ne comptent pas pour « none ».
NEUTRAL = ("load_skill", "calc_")


@dataclass
class Case:
    id: str
    text: str
    any: list[str] = field(default_factory=list)
    forbid: list[str] = field(default_factory=list)
    none: bool = False


@dataclass
class Outcome:
    case: Case
    answer: str
    tools: list[str]
    passed: bool
    reason: str
    cost_eur: float = 0.0
    latency_ms: int = 0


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


def _web(visitor: str, body: str) -> InboundMessage:
    if body.startswith("/"):
        return InboundMessage(
            channel="web",
            external_user_id=visitor,
            external_chat_id=visitor,
            kind=InboundKind.COMMAND,
            command=body[1:],
        )
    return InboundMessage(
        channel="web",
        external_user_id=visitor,
        external_chat_id=visitor,
        kind=InboundKind.TEXT,
        text=body,
    )


async def _turn(
    sessions: async_sessionmaker[AsyncSession], question: str, since: datetime
) -> dict[str, Any] | None:
    async with global_session(sessions) as session:
        row = (
            await session.execute(
                text(
                    "SELECT id, cost_eur, latency_ms FROM aiffel.demo_turns "
                    "WHERE question = :q AND at >= :since ORDER BY at DESC LIMIT 1"
                ),
                {"q": question, "since": since},
            )
        ).first()
        if row is None:
            return None
        tools = (
            await session.scalars(
                text("SELECT tool FROM aiffel.demo_tool_calls WHERE turn_id = :t ORDER BY seq"),
                {"t": row.id},
            )
        ).all()
    return {"tools": list(tools), "cost": float(row.cost_eur or 0), "ms": int(row.latency_ms)}


def _text(replies: list[OutboundMessage]) -> str:
    return "\n\n".join(r.text for r in replies if r.text)


async def run(
    dispatch: Dispatch, sessions: async_sessionmaker[AsyncSession], cases: list[Case]
) -> list[Outcome]:
    outcomes = []
    for case in cases:
        visitor = "golden-" + secrets.token_urlsafe(12)
        await dispatch(_web(visitor, "/start"))  # inscription du visiteur (avertissement)
        since = datetime.now(UTC)
        answer = _text(await dispatch(_web(visitor, case.text)))
        turn = await _turn(sessions, case.text, since)
        tools = turn["tools"] if turn else []
        passed, reason = judge(case, tools)
        if turn is None:
            passed, reason = False, "aucun tour au journal (modèle indisponible ou budget épuisé ?)"
        outcomes.append(
            Outcome(
                case,
                answer,
                tools,
                passed,
                reason,
                turn["cost"] if turn else 0.0,
                turn["ms"] if turn else 0,
            )
        )
    return outcomes


def report(outcomes: list[Outcome], model: str) -> str:
    passed = sum(o.passed for o in outcomes)
    cost = sum(o.cost_eur for o in outcomes)
    lines = [
        f"# Duke : {len(outcomes)} questions types",
        "",
        f"Modèle : {model} · outils corrects : {passed}/{len(outcomes)} · coût : {cost:.4f} €",
        "",
    ]
    for o in outcomes:
        mark = "✅" if o.passed else "❌"
        lines += [
            f"## {mark} {o.case.id}",
            "",
            f"**Question.** {o.case.text}",
            "",
            f"**Outils.** {', '.join(o.tools) or 'aucun'} ({o.reason}) · "
            f"{o.latency_ms / 1000:.1f} s · {o.cost_eur:.4f} €",
            "",
            "**Réponse.**",
            "",
            *(f"> {line}" if line else ">" for line in o.answer.splitlines()),
            "",
        ]
    return "\n".join(lines)
