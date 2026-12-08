"""Rechargement de la démo : un seul à la fois, état du dernier gardé en mémoire."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.vault import Keyring
from aiffel_demo.bundle import fetch_bundle, read_bundle
from aiffel_demo.journal import DemoState
from aiffel_demo.load import Caller, DemoFourmy, LoadResult, load_demo
from aiffel_demo.settings import DemoSettings

log = structlog.get_logger()


@dataclass
class ReloadStatus:
    state: Literal["idle", "running", "done", "failed"] = "idle"
    ref: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class DemoService:
    def __init__(
        self,
        settings: DemoSettings,
        sessions: async_sessionmaker[AsyncSession],
        keyring: Keyring,
        state: DemoState,
        http: httpx.AsyncClient,
        fourmy: DemoFourmy | None,
        lyvre: Caller | None,
    ) -> None:
        self.settings = settings
        self.sessions = sessions
        self.keyring = keyring
        self.state = state
        self.http = http
        self.fourmy = fourmy
        self.lyvre = lyvre
        self.status = ReloadStatus()
        self._running: asyncio.Task[ReloadStatus] | None = None

    def start(self, ref: str = "latest", path: Path | None = None) -> asyncio.Task[ReloadStatus]:
        """Lance un chargement ; s'il en tourne déjà un, renvoie celui-là."""
        if self._running is None or self._running.done():
            self.status = ReloadStatus("running", str(path or ref), datetime.now(UTC).isoformat())
            self._running = asyncio.create_task(self._run(ref, path))
        return self._running

    async def _run(self, ref: str, path: Path | None) -> ReloadStatus:
        try:
            bundle = (
                read_bundle(path)
                if path is not None
                else await fetch_bundle(
                    self.http,
                    self.settings.demo_data_repo,
                    ref,
                    self.settings.aiffel_demo_cache_dir,
                )
            )
            result: LoadResult = await load_demo(
                self.sessions,
                self.keyring,
                self.state,
                bundle,
                fourmy=self.fourmy,
                lyvre=self.lyvre,
                llm_model=self.settings.aiffel_demo_model,
            )
            self.status.state, self.status.ref = "done", bundle.ref
            self.status.result = {
                "version": result.version,
                "farm": result.farm_name,
                "created": result.created,
                "checks": result.checks,
            }
            log.info("demo.reloaded", version=result.version, checks=result.checks)
        except Exception as exc:
            self.status.state, self.status.error = "failed", str(exc)[:500]
            log.warning("demo.reload_failed", error=type(exc).__name__)
        self.status.finished_at = datetime.now(UTC).isoformat()
        return self.status
