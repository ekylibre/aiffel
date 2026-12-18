"""Assemblage des services à partir de la configuration (une seule fois par processus)."""

import uuid
from dataclasses import dataclass, field
from datetime import timedelta

import anthropic
import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aiffel.channels.base import InboundMessage, OutboundMessage
from aiffel.channels.dispatcher import Dispatcher
from aiffel.channels.fourmy_menu import FourmyMenu
from aiffel.channels.handlers import Handlers, placeholder_assistant
from aiffel.channels.identity import IdentityService
from aiffel.channels.lyvre_menu import LyvreMenu
from aiffel.channels.telegram.api import TelegramClient
from aiffel.connectors.lexicon.client import LexiconClient
from aiffel.connectors.plantnet.client import PlantNetClient
from aiffel.db.models import ChannelIdentity
from aiffel.db.session import global_session, make_engine, make_sessionmaker
from aiffel.deposits import TRACK_EVERY, DepositService, DepositTracker
from aiffel.extensions import (
    CoreServices,
    Extension,
    Notify,
    Periodic,
    context_lines,
    credit_policy,
    load_extensions,
    on_farm_created,
    on_tool_call,
    on_turn,
    on_usage,
    runtime_overlays,
)
from aiffel.farm_context import FarmContextService
from aiffel.farm_llm import FarmLLMService
from aiffel.fourmy import FourmyService
from aiffel.logging import configure_logging
from aiffel.lyvre import LyvreService
from aiffel.memory import MemoryService
from aiffel.orchestrator.agent import Orchestrator
from aiffel.orchestrator.llm import AnthropicProvider, Effort, LLMProvider
from aiffel.orchestrator.runtime import AgentRuntime
from aiffel.pairing import PairingResult, PairingService
from aiffel.providers.openrouter import OpenRouterProvider
from aiffel.settings import Settings, get_settings
from aiffel.source import source_url
from aiffel.tools.catalog import phase1_tools
from aiffel.tools.registry import ToolGateway
from aiffel.vault import Keyring, SecretValue
from aiffel.voice import VoiceService, WhisperTranscriber
from aiffel.worker import Worker


class ConfigurationError(RuntimeError):
    pass


def _require(value: SecretStr | None, name: str) -> str:
    if value is None or not value.get_secret_value():
        raise ConfigurationError(f"{name} est requis")
    return value.get_secret_value()


@dataclass
class Services:
    settings: Settings
    engine: AsyncEngine
    sessions: async_sessionmaker[AsyncSession]
    keyring: Keyring
    identities: IdentityService
    telegram: TelegramClient
    http: httpx.AsyncClient
    pairing: PairingService
    farms: FarmContextService
    lexicon: LexiconClient
    deposits: DepositService
    orchestrator: Orchestrator | None
    voice: VoiceService | None = None
    llm: FarmLLMService | None = None
    extensions: list[Extension] = field(default_factory=list)
    memory: MemoryService | None = None
    lyvre: LyvreService | None = None
    fourmy: FourmyService | None = None
    _dispatcher: Dispatcher | None = field(default=None, init=False)

    def handlers(self) -> Handlers:
        assistant = self.orchestrator.run_turn if self.orchestrator else placeholder_assistant
        return Handlers(
            self.pairing,
            self.farms,
            self.settings.public_base_url,
            assistant,
            voice=self.voice,
            llm=self.llm,
            extensions=self.extensions,
            memory=self.memory,
            lyvre=LyvreMenu(self.pairing, self.lyvre, self.settings.public_base_url)
            if self.lyvre is not None
            else None,
            fourmy=FourmyMenu(self.pairing, self.fourmy, self.settings.public_base_url)
            if self.fourmy is not None
            else None,
            bot_username=self.telegram.username,
            source_url=source_url(self.settings.source_url, self.settings.commit),
        )

    def dispatcher(self) -> Dispatcher:
        if self._dispatcher is None:
            handlers = self.handlers()
            self._dispatcher = Dispatcher(
                self.sessions, self.identities, handlers.unpaired, handlers.paired
            )
        return self._dispatcher

    def worker(self) -> Worker:
        periodic = [task for extension in self.extensions for task in extension.periodic]
        if self.fourmy is not None:
            # Suivi des propositions déposées dans Fourmy (ADR-12) : décision → message à l'auteur.
            tracker = DepositTracker(self.sessions, self.fourmy, self.notify_user)

            async def track() -> None:
                await tracker.run()

            periodic.append(Periodic("deposits", TRACK_EVERY, track))
        return Worker(self.dispatcher(), self.telegram, periodic)

    async def notify(self, identity_id: uuid.UUID, text: str) -> None:
        """Message proactif sur Telegram (meilleur effort)."""
        await _notifier(self.sessions, self.identities, self.telegram)(
            identity_id, OutboundMessage(text=text)
        )

    async def notify_user(self, user_id: uuid.UUID, message: OutboundMessage) -> None:
        """Message proactif à une personne, sur chacun de ses comptes de messagerie."""
        async with global_session(self.sessions) as session:
            identities = list(
                await session.scalars(
                    select(ChannelIdentity).where(
                        ChannelIdentity.user_id == user_id, ChannelIdentity.channel == "telegram"
                    )
                )
            )
        for identity in identities:
            chat_id = self.identities.external_id(identity)
            if chat_id:
                await self.telegram.send(chat_id, message)

    async def notify_paired(self, result: PairingResult) -> None:
        """Confirme le raccordement sur Telegram (meilleur effort)."""
        lines = [f"Connecté à la ferme {result.farm_name} ✅", *result.warnings]
        if result.role == "owner":
            lines.append("Invitez vos salariés avec /inviter.")
        lines.append("Posez-moi une question sur la ferme, ou essayez /aide.")
        await self.notify(result.identity_id, "\n\n".join(lines))

    async def aclose(self) -> None:
        for extension in self.extensions:
            if extension.aclose is not None:
                await extension.aclose()
        if self.llm is not None:
            await self.llm.aclose()
            await self.llm.http.aclose()
        if self.orchestrator is not None and self.orchestrator.plantnet is not None:
            await self.orchestrator.plantnet.aclose()
        await self.telegram.aclose()
        await self.http.aclose()
        await self.engine.dispose()


def make_provider(
    settings: Settings, model: str | None = None, effort: Effort | None = None
) -> LLMProvider | None:
    """Fournisseur de modèle choisi par la configuration ; ``None`` sans clé d'API."""
    model = model or settings.llm_model
    effort = effort or settings.llm_effort
    if settings.llm_provider == "openrouter":
        if settings.openrouter_api_key is None:
            return None
        return OpenRouterProvider(
            SecretValue(settings.openrouter_api_key.get_secret_value()),
            model,
            effort=effort,
            max_tokens=settings.llm_max_tokens,
        )
    if settings.anthropic_api_key is None:
        return None
    return AnthropicProvider(
        anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key.get_secret_value()),
        model,
        effort=effort,
        max_tokens=settings.llm_max_tokens,
    )


def _notifier(
    sessions: async_sessionmaker[AsyncSession],
    identities: IdentityService,
    telegram: TelegramClient,
) -> Notify:
    async def notify(identity_id: uuid.UUID, message: OutboundMessage) -> None:
        async with global_session(sessions) as session:
            identity = await session.get(ChannelIdentity, identity_id)
            chat_id = identities.external_id(identity) if identity else None
        if chat_id:
            await telegram.send(chat_id, message)

    return notify


def build_services(settings: Settings | None = None) -> Services:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    database_url = _require(settings.database_url, "AIFFEL_DATABASE_URL")
    master_key = _require(settings.master_key, "AIFFEL_MASTER_KEY")
    hash_salt = _require(settings.hash_salt, "AIFFEL_HASH_SALT")
    bot_token = _require(settings.telegram_bot_token, "AIFFEL_TELEGRAM_BOT_TOKEN")

    engine = make_engine(database_url)
    sessions = make_sessionmaker(engine)
    keyring = Keyring.parse(master_key)
    # Pas de redirection suivie : une adresse vérifiée ne doit pas renvoyer ailleurs (SSRF).
    http = httpx.AsyncClient(timeout=20.0, follow_redirects=False)
    farms = FarmContextService(sessions, keyring)
    lexicon = LexiconClient(settings.lexicon_mcp_url)
    lyvre = LyvreService(sessions, keyring, http, settings.lyvre_allowed_domains)
    fourmy = FourmyService(sessions, keyring, settings.fourmy_allowed_domains)
    deposits = DepositService(sessions)
    memory = MemoryService(sessions)
    telegram = TelegramClient(SecretValue(bot_token))
    identities = IdentityService(SecretValue(hash_salt), keyring)
    pairing = PairingService(
        sessions,
        keyring,
        timedelta(minutes=settings.pairing_code_ttl_minutes),
        fourmy=fourmy,
    )
    # Extensions installées (paiement…) : elles complètent l'assemblage ci-dessous.
    # Le répartiteur n'existe qu'une fois tout assemblé : les extensions l'appellent par ce relais.
    relay: list[Services] = []

    async def dispatch(message: InboundMessage) -> list[OutboundMessage]:
        return await relay[0].dispatcher().handle(message)

    extensions = load_extensions(
        CoreServices(
            settings,
            sessions,
            keyring,
            pairing,
            farms,
            _notifier(sessions, identities, telegram),
            dispatch,
        )
    )
    pairing.on_farm_created = on_farm_created(extensions)
    # Client propre aux modèles d'IA : réponses longues (outils, raisonnement).
    llm = FarmLLMService(
        sessions,
        keyring,
        settings,
        httpx.AsyncClient(timeout=120.0),
        credit_policy=credit_policy(extensions),
    )
    # L'agent tourne même sans clé d'Aiffel : une ferme peut apporter la sienne (/modele).
    orchestrator = Orchestrator(
        sessions,
        farms,
        make_provider(settings),
        ToolGateway(
            [*phase1_tools(), *(t for e in extensions for t in e.tools)],
            on_tool_call=on_tool_call(extensions),
        ),
        AgentRuntime.load(overlays=runtime_overlays(extensions)),
        lexicon=lexicon,
        max_iterations=settings.agent_max_iterations,
        model_label=f"{settings.llm_provider}:{settings.llm_model}",
        deposits=deposits,
        llm=llm,
        on_usage=on_usage(extensions),
        on_turn=on_turn(extensions),
        context_lines=context_lines(extensions),
        memory=memory,
        plantnet=(
            PlantNetClient(
                SecretValue(settings.plantnet_api_key.get_secret_value()),
                base_url=settings.plantnet_base_url,
            )
            if settings.plantnet_api_key
            else None
        ),
        lyvre=lyvre,
        fourmy=fourmy,
        fetch_photo=telegram.download,
        photo_max_bytes=settings.photo_max_bytes,
    )
    voice = (
        VoiceService(
            sessions,
            telegram.download,
            WhisperTranscriber(
                settings.whisper_model,
                settings.whisper_device,
                settings.whisper_compute_type,
                settings.whisper_language,
                settings.whisper_cache_dir,
            ),
            max_seconds=settings.voice_max_seconds,
            on_usage=on_usage(extensions),
        )
        if settings.stt_enabled
        else None
    )
    services = Services(
        settings=settings,
        engine=engine,
        sessions=sessions,
        keyring=keyring,
        identities=identities,
        telegram=telegram,
        http=http,
        pairing=pairing,
        farms=farms,
        lexicon=lexicon,
        deposits=deposits,
        orchestrator=orchestrator,
        voice=voice,
        llm=llm,
        extensions=extensions,
        memory=memory,
        lyvre=lyvre,
        fourmy=fourmy,
    )
    relay.append(services)
    return services


def is_fully_configured(settings: Settings) -> bool:
    return all(
        value is not None and value.get_secret_value()
        for value in (
            settings.database_url,
            settings.master_key,
            settings.hash_salt,
            settings.telegram_bot_token,
        )
    )
