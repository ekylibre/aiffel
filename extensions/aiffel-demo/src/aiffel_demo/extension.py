"""Fabrique de l'extension (entry point ``aiffel.extensions``) : rien hors d'une instance de démo."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import structlog

from aiffel.connectors.lyvre.client import LyvreClient
from aiffel.extensions import CoreServices, Extension, Periodic
from aiffel.fourmy import FourmyService
from aiffel.providers.catalog import by_key
from aiffel.settings import Settings
from aiffel.vault import Keyring, SecretValue
from aiffel_demo.budget import DailyBudget, Pricing, parse_prices
from aiffel_demo.export import Exporter
from aiffel_demo.journal import DemoState, Journal
from aiffel_demo.load import Caller, DemoFourmy
from aiffel_demo.lyvre import lyvre_demo_tools
from aiffel_demo.routes import admin_router
from aiffel_demo.s3 import S3Client
from aiffel_demo.service import DemoService
from aiffel_demo.settings import DemoSettings
from aiffel_demo.visitors import Visitors
from aiffel_demo.web import web_router

log = structlog.get_logger()

# Persona de la démo (ferme fictive, visiteurs) et savoir-faire propres à la démo : ils remplacent
# ceux du cœur du même nom. Fourmy passe par le connecteur du cœur (connexion créée par ``load``),
# qui annonce lui-même « Fourmy : connecté » dans le contexte.
RUNTIME_DIR = Path(__file__).with_name("runtime")
LYVRE_LINE = "- Lyvre (comptabilité) : connecté, en lecture"
DEMO_LINE = (
    "- Ferme de démonstration partagée (jeu ekylibre/demo-data, CC-BY-SA-4.0), remise à zéro "
    "chaque nuit"
)


def sources(
    settings: DemoSettings,
    http: httpx.AsyncClient,
    core: Settings,
    sessions: Any,
    keyring: Keyring,
) -> tuple[DemoFourmy, Caller | None]:
    """Fourmy de la démo (connecteur du cœur, clé de Duke) et appels aux outils de Lyvre."""
    if settings.fourmy_demo_api_key is None:
        raise RuntimeError("AIFFEL_DEMO=1 sans FOURMY_DEMO_API_KEY : Duke n'aurait pas Fourmy.")
    fourmy = DemoFourmy(
        FourmyService(sessions, keyring, core.fourmy_allowed_domains),
        settings.demo_fourmy_url,
        SecretValue(settings.fourmy_demo_api_key.get_secret_value()),
    )
    lyvre: Caller | None = None
    if settings.lyvre_demo_service_key is not None:
        lyvre = LyvreClient(
            http,
            settings.demo_lyvre_url,
            SecretValue(settings.lyvre_demo_service_key.get_secret_value()),
        ).call
    else:
        log.warning("demo.lyvre_key_missing")
    return fourmy, lyvre


def exporter(settings: DemoSettings, sessions: Any, http: httpx.AsyncClient) -> Exporter | None:
    """Export du journal vers S3, si le stockage est configuré."""
    access, secret = settings.aiffel_s3_access_key, settings.aiffel_s3_secret_key
    if not settings.aiffel_s3_endpoint or access is None or secret is None:
        log.warning("demo.s3_missing")
        return None
    s3 = S3Client(
        http,
        settings.aiffel_s3_endpoint,
        settings.aiffel_s3_bucket,
        access.get_secret_value(),
        secret.get_secret_value(),
        settings.aiffel_s3_region,
    )
    return Exporter(sessions, s3, settings.aiffel_s3_prefix)


def build(core: CoreServices, settings: DemoSettings | None = None) -> Extension | None:
    settings = settings or DemoSettings()
    if not settings.aiffel_demo:
        return None
    http = httpx.AsyncClient(follow_redirects=False)
    fourmy, lyvre = sources(settings, http, core.settings, core.sessions, core.keyring)
    state = DemoState(core.sessions)
    salt = core.settings.hash_salt
    key = salt.get_secret_value().encode() if salt else b"aiffel-demo"
    pricing = Pricing(parse_prices(settings.aiffel_demo_prices), settings.aiffel_demo_eur_per_usd)
    choice = by_key(settings.aiffel_demo_model)
    if choice is None:
        raise RuntimeError(f"AIFFEL_DEMO_MODEL inconnu : {settings.aiffel_demo_model}")
    budget = DailyBudget(pricing, Decimal(str(settings.aiffel_demo_daily_eur)), choice.model)
    journal = Journal(core.sessions, state, key, pricing)
    visitors = Visitors(core.sessions, state, settings.aiffel_demo_contact)
    service = DemoService(settings, core.sessions, core.keyring, state, http, fourmy, lyvre)

    async def context_lines(farm_id: uuid.UUID) -> list[str]:
        if farm_id != await state.farm_id():
            return []
        return [*([LYVRE_LINE] if lyvre else []), DEMO_LINE]

    export = exporter(settings, core.sessions, http)
    periodic = [Periodic("demo_export", timedelta(hours=1), export.tick)] if export else []

    tools = lyvre_demo_tools(lyvre, state.farm_id) if lyvre is not None else []
    return Extension(
        name="demo",
        tools=tools,
        runtime_dir=RUNTIME_DIR,
        routers=[
            admin_router(service),
            web_router(
                core.sessions,
                core.dispatch,
                key,
                settings.aiffel_demo_web_hourly,
                secure=core.settings.public_base_url.startswith("https://"),
            ),
        ],
        on_unpaired=visitors.on_unpaired,
        credit_policy=budget,
        on_usage=budget.on_usage,
        on_tool_call=journal.on_tool_call,
        on_turn=journal.on_turn,
        context_lines=context_lines,
        periodic=periodic,
        aclose=http.aclose,
    )
