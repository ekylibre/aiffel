"""Dépôts dans les logiciels cibles : registre et suivi des décisions (ADR-12, conception T2 §6).

- :class:`DepositService` garde chaque dépôt (table ``deposits``) et l'inscrit au journal d'audit.
- :class:`DepositTracker` est lancé par le worker toutes les 15 minutes. Pour chaque ferme qui a des
  propositions Fourmy en attente, il fait **un** appel ``etat_propositions`` avec la clé de la
  ferme, met à jour les états, et prévient l'auteur par un message produit par le code. Le
  commentaire du responsable est cité comme une donnée.
- Verrou ``FOR UPDATE SKIP LOCKED`` : deux workers ne préviennent jamais deux fois. Une ferme dont
  la clé est refusée, ou qui n'est plus ouverte, est sautée.

Quand Fourmy publiera ses événements (F-PLT-2), un webhook remplacera ce sondage.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.channels.base import OutboundMessage
from aiffel.connectors.fourmy.client import FourmyError
from aiffel.db import audit
from aiffel.db.models import Deposit
from aiffel.db.session import farm_session, global_session
from aiffel.fourmy import FourmyService
from aiffel.tools.registry import FourmyLike

log = structlog.get_logger()

NotifyUser = Callable[[uuid.UUID, OutboundMessage], Awaitable[None]]
TRACK_EVERY: Final = timedelta(minutes=15)
# Fourmy fait expirer une proposition après 90 jours sans décision.
MAX_AGE: Final = timedelta(days=90)
MAX_PAGES = 5
NOTE_MAX_CHARS = 500
# États de ``etat_propositions`` (libellés de Fourmy, en minuscules) → état du dépôt.
STATUS_OF: Final = {
    "en attente": "pending",
    "acceptée": "accepted",
    "acceptée après correction": "corrected",
    "refusée": "refused",
    "expirée": "expired",
}
NOTICES: Final = {
    "accepted": "✅ Votre proposition « {summary} » a été acceptée dans Fourmy.",
    "corrected": "✏️ Votre proposition « {summary} » a été acceptée après correction dans Fourmy.",
    "refused": "❌ Votre proposition « {summary} » a été refusée dans Fourmy.",
    "expired": "⌛ Votre proposition « {summary} » a expiré dans Fourmy (90 jours sans décision).",
}


@dataclass
class DepositService:
    sessions: async_sessionmaker[AsyncSession]

    async def record(
        self,
        farm_id: uuid.UUID,
        user_id: uuid.UUID,
        connector: str,
        kind: str,
        external_ref: str,
        summary: str,
        *,
        deposit_id: uuid.UUID | None = None,
        status: str = "pending",
    ) -> None:
        """Garde un dépôt et l'inscrit au journal.

        ``deposit_id`` : identifiant choisi par l'appelant (``external_ref`` envoyée à Lyvre) ;
        ``status`` : ``unknown`` pour un dépôt dont l'état n'est pas lisible (brouillons Lyvre).
        """
        async with farm_session(self.sessions, farm_id) as session:
            session.add(
                Deposit(
                    id=deposit_id or uuid.uuid4(),
                    status=status,
                    farm_id=farm_id,
                    user_id=user_id,
                    connector=connector,
                    kind=kind,
                    external_ref=external_ref,
                    summary=summary,
                )
            )
            await audit.append(
                session,
                farm_id,
                "deposit.created",
                actor_user_id=user_id,
                target=f"{connector}:{external_ref}",
                details={"kind": kind},
            )
        log.info("deposit.created", connector=connector, kind=kind)


def notice(summary: str, status: str, note: str | None) -> str:
    """Message à l'auteur, produit par le code ; le commentaire du responsable est cité tel quel."""
    message = NOTICES[status].format(summary=summary)
    cleaned = " ".join((note or "").split())[:NOTE_MAX_CHARS]
    if cleaned and status in ("corrected", "refused"):
        message += f"\nCommentaire du responsable (cité tel quel) : « {cleaned} »"
    return message


@dataclass
class DepositTracker:
    sessions: async_sessionmaker[AsyncSession]
    fourmy: FourmyService
    notify_user: NotifyUser

    async def run(self) -> int:
        """Un passage sur toutes les fermes ; renvoie le nombre de messages envoyés."""
        since = datetime.now(UTC) - MAX_AGE
        async with global_session(self.sessions) as session:
            farms = list(
                await session.scalars(
                    text("SELECT aiffel.farms_with_pending_deposits('fourmy', :since)"),
                    {"since": since},
                )
            )
        sent = 0
        for farm_id in farms:
            try:
                sent += await self.check_farm(farm_id, since)
            except Exception as exc:
                log.exception("deposits.farm_failed", error=type(exc).__name__)
        return sent

    async def check_farm(self, farm_id: uuid.UUID, since: datetime) -> int:
        access = await self.fourmy.access(farm_id)
        if access is None:  # clé à refaire ou retirée : rien à demander à Fourmy
            return 0
        notices: list[tuple[uuid.UUID, str]] = []
        async with farm_session(self.sessions, farm_id) as session:
            pending = list(
                await session.scalars(
                    select(Deposit)
                    .where(
                        Deposit.connector == "fourmy",
                        Deposit.status == "pending",
                        Deposit.created_at >= since,
                    )
                    .with_for_update(skip_locked=True)
                )
            )
            if not pending:
                return 0
            try:
                states = await _states(access.client)
            except FourmyError as exc:
                log.info("deposits.skipped", reason=type(exc).__name__)
                return 0
            now = datetime.now(UTC)
            for deposit in pending:
                deposit.checked_at = now
                status, note = states.get(deposit.external_ref, ("pending", None))
                if status == "pending":
                    continue
                deposit.status, deposit.closed_at, deposit.notified_at = status, now, now
                await audit.append(
                    session,
                    farm_id,
                    "deposit.decided",
                    target=f"fourmy:{deposit.external_ref}",
                    details={"status": status},
                )
                notices.append((deposit.user_id, notice(deposit.summary, status, note)))
        for user_id, message in notices:
            try:
                await self.notify_user(user_id, OutboundMessage(text=message))
            except Exception as exc:
                log.warning("deposits.notify_failed", error=type(exc).__name__)
        log.info("deposits.checked", pending=len(pending), decided=len(notices))
        return len(notices)


async def _states(client: FourmyLike) -> dict[str, tuple[str, str | None]]:
    """État de chaque proposition déposée avec la clé (quelques pages au plus)."""
    states: dict[str, tuple[str, str | None]] = {}
    cursor: str | None = None
    for _ in range(MAX_PAGES):
        data: Any = await client.call("etat_propositions", {"curseur": cursor} if cursor else {})
        rows = data.get("propositions") if isinstance(data, dict) else None
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            status = STATUS_OF.get(str(row.get("etat") or "").strip().lower(), "unknown")
            decision = row.get("decision")
            note = decision.get("note") if isinstance(decision, dict) else None
            states[str(row["id"])] = (status, str(note) if note else None)
        cursor = data.get("curseur_suivant") if isinstance(data, dict) else None
        if not cursor:
            break
    return states
