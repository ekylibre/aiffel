"""État de la démo et journal des échanges (tables ``demo_*``), par les crochets du cœur.

Le visiteur n'est jamais enregistré en clair : un HMAC de son utilisateur Aiffel, dont la clé
(``AIFFEL_DEMO_VISITOR_KEY``) reste hors de la base.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.session import global_session
from aiffel.extensions import ToolCallEvent, TurnEvent
from aiffel_demo.budget import Pricing

RESULT_MAX_BYTES = 64 * 1024
STATE_TTL_S = 30.0


def truncate(value: str, limit: int = RESULT_MAX_BYTES) -> str:
    raw = value.encode("utf-8")
    if len(raw) <= limit:
        return value
    return raw[:limit].decode("utf-8", errors="ignore") + "…[tronqué]"


class DemoState:
    """Ferme de démo d'Aiffel et version du jeu chargé (écrites par le chargeur), en cache court."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions
        self._cache: tuple[float, dict[str, str]] | None = None

    async def values(self) -> dict[str, str]:
        now = time.monotonic()
        if self._cache is None or now - self._cache[0] > STATE_TTL_S:
            async with global_session(self.sessions) as session:
                rows = await session.execute(text("SELECT key, value FROM aiffel.demo_state"))
                self._cache = (now, {str(k): str(v) for k, v in rows})
        return self._cache[1]

    async def farm_id(self) -> uuid.UUID | None:
        value = (await self.values()).get("farm_id")
        return uuid.UUID(value) if value else None

    async def dataset_version(self) -> str | None:
        return (await self.values()).get("dataset_version")

    async def set(self, session: AsyncSession, **values: str) -> None:
        for key, value in values.items():
            await session.execute(
                text(
                    "INSERT INTO aiffel.demo_state (key, value) VALUES (:k, :v) "
                    "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now()"
                ),
                {"k": key, "v": value},
            )
        self._cache = None


class Journal:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        state: DemoState,
        visitor_key: bytes,
        pricing: Pricing | None = None,
    ) -> None:
        self.sessions = sessions
        self.pricing = pricing
        self.state = state
        self._visitor_key = visitor_key

    def visitor(self, user_id: uuid.UUID) -> str:
        return hmac.new(self._visitor_key, user_id.bytes, hashlib.sha256).hexdigest()[:16]

    async def _is_demo(self, farm_id: uuid.UUID) -> bool:
        return farm_id == await self.state.farm_id()

    async def on_tool_call(self, event: ToolCallEvent) -> None:
        if not await self._is_demo(event.farm_id):
            return
        async with global_session(self.sessions) as session:
            await session.execute(
                text(
                    "INSERT INTO aiffel.demo_tool_calls "
                    "(turn_id, seq, tool, arguments, result, status, duration_ms) "
                    "VALUES (:turn, :seq, :tool, CAST(:args AS jsonb), :result, :status, :ms)"
                ),
                {
                    "turn": event.turn_id,
                    "seq": event.seq,
                    "tool": event.name,
                    "args": json.dumps(event.arguments, ensure_ascii=False, default=str),
                    "result": truncate(event.result),
                    "status": event.status,
                    "ms": event.duration_ms,
                },
            )

    async def on_turn(self, event: TurnEvent) -> None:
        if not await self._is_demo(event.farm_id):
            return
        version = await self.state.dataset_version()
        cost = (
            self.pricing.cost_eur(
                event.model,
                event.tokens_in,
                event.tokens_out,
                event.cache_read_tokens,
                event.cache_write_tokens,
            )
            if self.pricing is not None
            else 0
        )
        async with global_session(self.sessions) as session:
            await session.execute(
                text(
                    "INSERT INTO aiffel.demo_turns (id, at, channel, visitor, question, answer, "
                    "model, tokens_in, tokens_out, cost_eur, latency_ms, tool_calls, outcome, "
                    "dataset_version) VALUES (:id, :at, :channel, :visitor, :question, :answer, "
                    ":model, :tin, :tout, :cost, :ms, :calls, :outcome, :version)"
                ),
                {
                    "id": event.turn_id,
                    "at": event.at,
                    "channel": event.channel,
                    "visitor": self.visitor(event.user_id),
                    "question": truncate(event.question, 16 * 1024),
                    "answer": truncate(event.answer, 64 * 1024),
                    "model": event.model,
                    "tin": event.tokens_in,
                    "tout": event.tokens_out,
                    "cost": cost,
                    "ms": event.latency_ms,
                    "calls": event.tool_calls,
                    "outcome": event.outcome,
                    "version": version,
                },
            )
