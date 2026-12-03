"""Export quotidien du journal de la démo (lot W3.6, conception §8.5).

Un objet par jour (heure de Paris) : ``<préfixe>AAAA/MM/JJ.jsonl.gz``, un tour par ligne avec ses
appels d'outils, compressé de façon reproductible. Le jour est noté dans ``demo_exports`` (objet,
nombre de tours, SHA-256). Les tours de plus de ``RETENTION_DAYS`` jours **déjà exportés** sont
ensuite supprimés de la base ; l'effacement des objets après 365 jours se fait sur le stockage.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.session import global_session
from aiffel_demo.s3 import S3Client

log = structlog.get_logger()

PARIS = ZoneInfo("Europe/Paris")
RETENTION_DAYS = 30


@dataclass(frozen=True)
class ExportResult:
    day: date
    key: str
    turns: int
    sha256: str
    skipped: bool = False


def bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(), PARIS)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def object_key(prefix: str, day: date) -> str:
    return f"{prefix}{day:%Y/%m/%d}.jsonl.gz"


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


async def day_turns(session: AsyncSession, day: date) -> list[dict[str, Any]]:
    start, end = bounds(day)
    turns = [
        {k: _plain(v) for k, v in row.items()}
        for row in (
            await session.execute(
                text(
                    "SELECT id, at, channel, visitor, question, answer, model, tokens_in, "
                    "tokens_out, cost_eur, latency_ms, tool_calls, outcome, dataset_version "
                    "FROM aiffel.demo_turns WHERE at >= :s AND at < :e ORDER BY at, id"
                ),
                {"s": start, "e": end},
            )
        ).mappings()
    ]
    calls: dict[str, list[dict[str, Any]]] = {}
    if turns:
        rows = await session.execute(
            text(
                "SELECT turn_id, seq, tool, arguments, result, status, duration_ms "
                "FROM aiffel.demo_tool_calls WHERE turn_id = ANY(:ids) ORDER BY turn_id, seq, id"
            ),
            {"ids": [uuid.UUID(t["id"]) for t in turns]},
        )
        for row in rows.mappings():
            item = {k: _plain(v) for k, v in row.items() if k != "turn_id"}
            calls.setdefault(str(row["turn_id"]), []).append(item)
    for turn in turns:
        turn["calls"] = calls.get(turn["id"], [])
    return turns


def encode(turns: list[dict[str, Any]]) -> bytes:
    lines = "".join(json.dumps(t, ensure_ascii=False, sort_keys=True) + "\n" for t in turns)
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as archive:
        archive.write(lines.encode("utf-8"))
    return buffer.getvalue()


def decode(data: bytes) -> list[dict[str, Any]]:
    return [json.loads(line) for line in gzip.decompress(data).decode("utf-8").splitlines() if line]


class Exporter:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], s3: S3Client, prefix: str
    ) -> None:
        self.sessions = sessions
        self.s3 = s3
        self.prefix = prefix

    async def export_day(self, day: date, *, force: bool = False) -> ExportResult:
        key = object_key(self.prefix, day)
        async with global_session(self.sessions) as session:
            # Un seul export à la fois, tous processus confondus (worker, commande).
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('aiffel_demo.export'))")
            )
            done = (
                await session.execute(
                    text("SELECT turns, sha256 FROM aiffel.demo_exports WHERE day = :d"), {"d": day}
                )
            ).first()
            if done is not None and not force:
                return ExportResult(day, key, int(done[0]), str(done[1]), skipped=True)
            turns = await day_turns(session, day)
            data = encode(turns)
            digest = hashlib.sha256(data).hexdigest()
            await self.s3.put(key, data, "application/gzip")
            await session.execute(
                text(
                    "INSERT INTO aiffel.demo_exports (day, object, turns, sha256) "
                    "VALUES (:d, :o, :n, :h) ON CONFLICT (day) DO UPDATE SET object = excluded.object, "
                    "turns = excluded.turns, sha256 = excluded.sha256, at = now()"
                ),
                {"d": day, "o": f"{self.s3.bucket}/{key}", "n": len(turns), "h": digest},
            )
        log.info("demo.exported", turns=len(turns))
        return ExportResult(day, key, len(turns), digest)

    async def purge(self, today: date) -> int:
        """Supprime les tours de plus de ``RETENTION_DAYS`` jours dont le jour est exporté."""
        limit, _ = bounds(today - timedelta(days=RETENTION_DAYS))
        async with global_session(self.sessions) as session:
            exported = [
                d
                for (d,) in await session.execute(
                    text("SELECT day FROM aiffel.demo_exports WHERE day < :d"),
                    {"d": today - timedelta(days=RETENTION_DAYS)},
                )
            ]
            removed = 0
            for day in exported:
                start, end = bounds(day)
                await session.execute(
                    text(
                        "DELETE FROM aiffel.demo_tool_calls WHERE turn_id IN (SELECT id FROM "
                        "aiffel.demo_turns WHERE at >= :s AND at < :e AND at < :l)"
                    ),
                    {"s": start, "e": end, "l": limit},
                )
                result = await session.execute(
                    text("DELETE FROM aiffel.demo_turns WHERE at >= :s AND at < :e AND at < :l"),
                    {"s": start, "e": end, "l": limit},
                )
                removed += int(getattr(result, "rowcount", 0) or 0)
        if removed:
            log.info("demo.purged", turns=removed)
        return removed

    async def tick(self, now: datetime | None = None) -> None:
        """Tâche horaire : exporte la veille (une fois), puis purge."""
        today = (now or datetime.now(UTC)).astimezone(PARIS).date()
        await self.export_day(today - timedelta(days=1))
        await self.purge(today)
