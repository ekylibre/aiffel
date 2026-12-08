"""Appairage (A3) : codes à usage unique, /ferme, page /connect et secrets (faux Fourmy, vrai
Postgres). Les parcours propres à Fourmy (invitation, /fourmy) sont dans
``test_fourmy_pairing.py``."""

import re
from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.app.web_routes import CSRF_COOKIE, web_router
from aiffel.channels.base import InboundKind, InboundMessage
from aiffel.channels.dispatcher import Caller
from aiffel.channels.fourmy_menu import FourmyMenu
from aiffel.channels.handlers import NO_FOURMY, Handlers
from aiffel.db.models import ChannelIdentity, Connection, Membership
from aiffel.db.session import farm_session, global_session
from aiffel.farm_context import FarmContextService
from aiffel.fourmy import FourmyConnectError
from aiffel.orchestrator.agent import FOURMY_RECONNECT_WORKER
from aiffel.pairing import PAIRING_MAX_ATTEMPTS, PairingError, PairingResult, PairingService
from aiffel.vault import Keyring, SecretValue
from tests.fake_fourmy import FOURMY_KEY, FOURMY_URL, FakeFourmy
from tests.paired_farm import fourmy_service, identity, pair_farm

Sessions = async_sessionmaker[AsyncSession]
WRONG_KEY = "fmy_mauvaise_0123456789abcd"


@pytest.fixture
async def clean(owner_sessions: Sessions) -> None:
    async with owner_sessions() as session, session.begin():
        await session.execute(
            text(
                "TRUNCATE aiffel.pairing_codes, aiffel.channel_identities, aiffel.connections, "
                "aiffel.memberships, aiffel.source_map, aiffel.secrets CASCADE"
            )
        )


@pytest.fixture
def fake(clean: None) -> FakeFourmy:
    return FakeFourmy()


@pytest.fixture
def pairing(app_sessions: Sessions, keyring: Keyring, fake: FakeFourmy) -> PairingService:
    return PairingService(
        app_sessions,
        keyring,
        timedelta(minutes=15),
        fourmy=fourmy_service(app_sessions, keyring, fake),
    )


async def _complete(pairing: PairingService, code: str, key: str = FOURMY_KEY) -> PairingResult:
    return await pairing.complete_fourmy(code, FOURMY_URL, SecretValue(key))


async def test_owner_pairs_and_the_identity_is_linked(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    chef = await identity(app_sessions, keyring, "111")
    owner = await _complete(pairing, await pairing.create_code(chef))
    assert owner.farm_created and owner.role == "owner" and owner.farm_name == "GAEC des Essais"
    async with farm_session(app_sessions, owner.farm_id) as session:
        members = {m.user_id: m.role for m in await session.scalars(select(Membership))}
        connector = (await session.scalars(select(Connection.connector))).one()
    assert members == {owner.user_id: "owner"} and connector == "fourmy"
    async with global_session(app_sessions) as session:
        linked = await session.get(ChannelIdentity, chef)
    assert linked is not None and linked.user_id == owner.user_id


async def test_the_key_is_never_stored_in_clear(
    pairing: PairingService, app_sessions: Sessions, owner_sessions: Sessions, keyring: Keyring
) -> None:
    result = await _complete(
        pairing, await pairing.create_code(await identity(app_sessions, keyring, "333"))
    )
    async with owner_sessions() as session:
        tables = (
            await session.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'aiffel'")
            )
        ).all()
        parts = [
            await session.scalar(
                text(f"SELECT coalesce(string_agg(t::text, ' '), '') FROM aiffel.{table} t")
            )
            for table in tables
        ]
    assert FOURMY_KEY not in " ".join(parts)  # la clé n'est stockée que chiffrée
    assert result.farm_created


async def test_code_is_single_use_and_bounded(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    who = await identity(app_sessions, keyring, "444")
    code = await pairing.create_code(who)
    await _complete(pairing, code)
    with pytest.raises(PairingError):
        await _complete(pairing, code)

    code = await pairing.create_code(who)
    for _ in range(PAIRING_MAX_ATTEMPTS):
        with pytest.raises(FourmyConnectError):
            await _complete(pairing, code, WRONG_KEY)
        await pairing.record_failure(code)
    with pytest.raises(PairingError):
        await pairing.check_code(code)

    first = await pairing.create_code(who)
    await pairing.create_code(who)  # un nouveau code annule le précédent
    with pytest.raises(PairingError):
        await pairing.check_code(first)


async def test_expired_code(app_sessions: Sessions, keyring: Keyring, clean: None) -> None:
    service = PairingService(app_sessions, keyring, timedelta(seconds=-1))
    code = await service.create_code(await identity(app_sessions, keyring, "555"))
    with pytest.raises(PairingError):
        await service.check_code(code)


def _command(name: str, chat: str) -> InboundMessage:
    return InboundMessage(
        channel="telegram",
        external_user_id=chat,
        external_chat_id=chat,
        kind=InboundKind.COMMAND,
        command=name,
    )


async def test_farm_summary_reads_fourmy_and_a_refused_key_is_reported(
    app_sessions: Sessions, keyring: Keyring, clean: None
) -> None:
    farm = await pair_farm(app_sessions, keyring, owner_chat="666", worker_chat="667")
    assert farm.worker is not None
    handlers = Handlers(
        farm.pairing,
        FarmContextService(app_sessions, keyring),
        "https://app.aiffel.org",
        fourmy=FourmyMenu(farm.pairing, farm.fourmy, "https://app.aiffel.org"),
    )
    owner = Caller(identity_id=farm.owner.identity_id, user_id=farm.owner.user_id)
    worker = Caller(identity_id=farm.worker.identity_id, user_id=farm.worker.user_id)

    [summary] = await handlers.paired(owner, _command("ferme", "666"))
    assert "Ferme GAEC des Essais (exploitant)" in summary.text and "2 parcelle(s)" in summary.text
    assert "• Grands Champs" in summary.text and "Source : Fourmy" in summary.text
    [started] = await handlers.paired(owner, _command("start", "666"))
    assert "connecté à la ferme GAEC des Essais" in started.text

    farm.fake.revoked = True  # clé révoquée dans Fourmy
    [refused] = await handlers.paired(worker, _command("ferme", "667"))
    assert refused.text == FOURMY_RECONNECT_WORKER
    status = await farm.fourmy.status(farm.owner.farm_id)
    assert status is not None and status.status == "needs_reconnect"
    [again] = await handlers.paired(owner, _command("ferme", "666"))
    assert again.text == NO_FOURMY  # plus de clé active : rien n'est appelé
    [menu] = await handlers.paired(owner, _command("start", "666"))
    assert menu.buttons  # /start renvoie l'exploitant vers une nouvelle clé (/fourmy)


# --- Page web ---


@pytest.fixture
async def web(pairing: PairingService) -> AsyncIterator[tuple[AsyncClient, list[PairingResult]]]:
    notified: list[PairingResult] = []

    async def on_paired(result: PairingResult) -> None:
        notified.append(result)

    app = FastAPI()
    app.include_router(web_router(pairing, on_paired, secure_cookies=False))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, notified


async def _form(client: AsyncClient, code: str) -> str:
    page = await client.get("/connect", params={"c": code})
    assert page.status_code == 200
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"
    match = re.search(r'name="csrf" value="([^"]+)"', page.text)
    assert match
    return match.group(1)


async def test_web_rejects_bad_csrf_and_private_addresses(
    web: tuple[AsyncClient, list[PairingResult]],
    pairing: PairingService,
    app_sessions: Sessions,
    keyring: Keyring,
    fake: FakeFourmy,
) -> None:
    client, notified = web
    code = await pairing.create_code(await identity(app_sessions, keyring, "888"))
    csrf = await _form(client, code)

    client.cookies.set(CSRF_COOKIE, "autre", path="/connect")
    forged = await client.post(
        "/connect", data={"c": code, "csrf": csrf, "url": FOURMY_URL, "key": FOURMY_KEY}
    )
    assert forged.status_code == 400

    client.cookies.clear()
    csrf = await _form(client, code)
    ssrf = await client.post(
        "/connect",
        data={"c": code, "csrf": csrf, "url": "http://169.254.169.254", "key": FOURMY_KEY},
    )
    assert ssrf.status_code == 422
    assert not fake.api_keys and not notified  # aucun appel sortant n'a été fait


async def test_web_unknown_code(web: tuple[AsyncClient, list[PairingResult]]) -> None:
    client, _ = web
    response = await client.get("/connect", params={"c": "inconnu"})
    assert response.status_code == 410 and "/start" in response.text
