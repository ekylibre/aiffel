"""Fabrique de l'extension (entry point ``aiffel.extensions``) : rien hors d'une instance de démo."""

from __future__ import annotations

import os
import secrets
import uuid

import structlog

from aiffel.extensions import CoreServices, Extension
from aiffel_demo.fourmy import FourmyMcp, fourmy_tools
from aiffel_demo.journal import DemoState, Journal
from aiffel_demo.settings import DemoSettings

log = structlog.get_logger()

FOURMY_LINE = (
    "- Fourmy (gestion de la ferme) : connecté ; ferme de démonstration, remise à zéro chaque nuit"
)


def build(core: CoreServices, settings: DemoSettings | None = None) -> Extension | None:
    settings = settings or DemoSettings()
    if not settings.aiffel_demo:
        return None
    if settings.fourmy_demo_api_key is None:
        raise RuntimeError("AIFFEL_DEMO=1 sans FOURMY_DEMO_API_KEY : Duke n'aurait pas Fourmy.")
    key = os.environ.get("AIFFEL_DEMO_VISITOR_KEY")
    if not key:
        # Pseudonymes stables le temps du processus seulement.
        log.warning("demo.visitor_key_missing")
    state = DemoState(core.sessions)
    journal = Journal(core.sessions, state, key.encode() if key else secrets.token_bytes(32))
    fourmy = FourmyMcp(settings.demo_fourmy_url, settings.fourmy_demo_api_key.get_secret_value())

    async def context_lines(farm_id: uuid.UUID) -> list[str]:
        return [FOURMY_LINE] if farm_id == await state.farm_id() else []

    return Extension(
        name="demo",
        tools=fourmy_tools(fourmy.call, state.farm_id),
        on_tool_call=journal.on_tool_call,
        on_turn=journal.on_turn,
        context_lines=context_lines,
    )
