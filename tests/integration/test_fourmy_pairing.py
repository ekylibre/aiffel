"""Appairage par Fourmy, /fourmy et /inviter (T2 lot F2) : vrai Postgres, faux Fourmy."""

import re
import uuid
from datetime import timedelta

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.app.fourmy_routes import fourmy_router
from aiffel.app.web_routes import web_router
from aiffel.channels.base import InboundKind, InboundMessage, OutboundMessage
from aiffel.channels.dispatcher import Caller, Dispatcher
from aiffel.channels.fourmy_menu import OWNER_ONLY, FourmyMenu
from aiffel.channels.handlers import INVITE_OWNER_ONLY, Handlers
from aiffel.channels.identity import IdentityService
from aiffel.db.models import AuditLog, Connection, Membership, Secret
from aiffel.db.session import farm_session, global_session
from aiffel.farm_context import FarmContextService
from aiffel.fourmy import FourmyConnectError, FourmyService
from aiffel.pairing import (
    NO_PROPOSE,
    PURPOSE_FOURMY,
    PairingError,
    PairingResult,
    PairingService,
)
from aiffel.vault import Keyring, SecretValue
from tests.fake_fourmy import FOURMY_KEY, FOURMY_URL, FakeFourmy, public_dns

Sessions = async_sessionmaker[AsyncSession]
OTHER_KEY = "fmy_other_0123456789abcdefgh"
SALT = SecretValue("sel")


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


def _fourmy(sessions: Sessions, keyring: Keyring, fake: FakeFourmy) -> FourmyService:
    return FourmyService(sessions, keyring, http_factory=fake.http, resolve=public_dns)


@pytest.fixture
def pairing(app_sessions: Sessions, keyring: Keyring, fake: FakeFourmy) -> PairingService:
    return PairingService(
        app_sessions,
        keyring,
        None,  # type: ignore[arg-type]  # pas d'Ekylibre ici
        timedelta(minutes=15),
        fourmy=_fourmy(app_sessions, keyring, fake),
    )


async def _identity(sessions: Sessions, keyring: Keyring, chat: str) -> uuid.UUID:
    async with global_session(sessions) as session:
        return (await IdentityService(SALT, keyring).resolve(session, "telegram", chat)).id


async def _pair(
    pairing: PairingService, identity: uuid.UUID, key: str = FOURMY_KEY
) -> PairingResult:
    return await pairing.complete_fourmy(
        await pairing.create_code(identity), "fourmy.test", SecretValue(key)
    )


def _start(args: str | None = None, chat: str = "9001") -> InboundMessage:
    return InboundMessage(
        channel="telegram",
        external_user_id=chat,
        external_chat_id=chat,
        kind=InboundKind.COMMAND,
        command="start",
        command_args=args,
    )


def _command(name: str, chat: str) -> InboundMessage:
    return _start(chat=chat).model_copy(update={"command": name})


async def test_first_person_creates_the_farm_as_owner(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring, fake: FakeFourmy
) -> None:
    owner = await _pair(pairing, await _identity(app_sessions, keyring, "101"))
    assert owner.farm_created and owner.role == "owner" and owner.farm_name == "GAEC des Essais"
    assert owner.warnings == ()

    async with farm_session(app_sessions, owner.farm_id) as session:
        connection = (await session.scalars(select(Connection))).one()
        assert (connection.connector, connection.tenant, connection.status) == (
            "fourmy",
            "f-0001",
            "active",
        )
        assert connection.base_url == FOURMY_URL
        secret = (await session.scalars(select(Secret))).one()
        assert FOURMY_KEY.encode() not in secret.ciphertext
        paired = (
            await session.scalars(select(AuditLog).where(AuditLog.action == "connection.paired"))
        ).one()
        assert paired.details == {"role": "owner", "farm_created": True, "key_stored": True}
        member = (await session.scalars(select(Membership))).one()
        assert (member.user_id, member.role) == (owner.user_id, "owner")


async def test_second_person_with_a_key_joins_without_replacing_it(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    owner = await _pair(pairing, await _identity(app_sessions, keyring, "102"))
    other = await _pair(pairing, await _identity(app_sessions, keyring, "103"))
    assert other.farm_id == owner.farm_id and not other.farm_created
    assert other.role == "owner" and other.user_id != owner.user_id  # H1
    async with farm_session(app_sessions, owner.farm_id) as session:
        connection = (await session.scalars(select(Connection))).one()
        assert connection.user_id == owner.user_id  # la clé active reste celle du premier
        roles = sorted(m.role for m in await session.scalars(select(Membership)))
    assert roles == ["owner", "owner"]


async def test_key_without_proposals_warns(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring, fake: FakeFourmy
) -> None:
    fake.can_propose = False
    result = await _pair(pairing, await _identity(app_sessions, keyring, "104"))
    assert result.warnings == (NO_PROPOSE,)


@pytest.mark.parametrize(
    ("url", "key", "message"),
    [
        ("fourmy.test", "fmy_refusee_0123456789abc", "/fourmy"),
        ("http://fourmy.test", FOURMY_KEY, "Adresse Fourmy"),
        ("fourmy.test", "sk-pas-une-cle-fourmy-00", "fmy_"),
    ],
)
async def test_refused_key_or_address_creates_nothing(
    pairing: PairingService,
    app_sessions: Sessions,
    keyring: Keyring,
    url: str,
    key: str,
    message: str,
) -> None:
    identity = await _identity(app_sessions, keyring, "105")
    code = await pairing.create_code(identity)
    with pytest.raises(FourmyConnectError, match=message) as refused:
        await pairing.complete_fourmy(code, url, SecretValue(key))
    assert key not in str(refused.value)
    assert await pairing.user_of(identity) is None
    assert await pairing.check_code(code) == identity  # le lien reste utilisable


async def test_private_address_is_refused_before_any_call(
    app_sessions: Sessions, keyring: Keyring, fake: FakeFourmy
) -> None:
    async def private(host: str) -> list[str]:
        return ["10.0.0.4"]

    service = FourmyService(app_sessions, keyring, http_factory=fake.http, resolve=private)
    with pytest.raises(FourmyConnectError, match="Adresse Fourmy"):
        await service.check("https://intranet.example.fr", SecretValue(FOURMY_KEY))
    assert not fake.api_keys


async def test_a_code_serves_once(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    identity = await _identity(app_sessions, keyring, "106")
    code = await pairing.create_code(identity)
    await pairing.complete_fourmy(code, FOURMY_URL, SecretValue(FOURMY_KEY))
    with pytest.raises(PairingError):
        await pairing.complete_fourmy(code, FOURMY_URL, SecretValue(FOURMY_KEY))


# --- Invitations ---


async def test_invited_worker_joins_once(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    owner = await _pair(pairing, await _identity(app_sessions, keyring, "201"))
    code = await pairing.create_invite(owner.farm_id, owner.user_id, owner.identity_id)
    salarie = await _identity(app_sessions, keyring, "202")
    worker = await pairing.accept_invite(code, salarie)
    assert (worker.farm_id, worker.role) == (owner.farm_id, "worker")

    async with farm_session(app_sessions, owner.farm_id) as session:
        member = (
            await session.scalars(select(Membership).where(Membership.user_id == worker.user_id))
        ).one()
        assert (member.role, member.can_validate) == ("worker", False)
        invited = (
            await session.scalars(select(AuditLog).where(AuditLog.action == "member.invited"))
        ).one()
        assert invited.details == {"invited_by": str(owner.user_id)}

    with pytest.raises(PairingError, match="plus valable"):
        await pairing.accept_invite(code, await _identity(app_sessions, keyring, "203"))


async def test_expired_invite_and_worker_invites_are_refused(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    owner = await _pair(pairing, await _identity(app_sessions, keyring, "211"))
    pairing.invite_ttl = timedelta(seconds=-1)
    stale = await pairing.create_invite(owner.farm_id, owner.user_id, owner.identity_id)
    with pytest.raises(PairingError, match="plus valable"):
        await pairing.accept_invite(stale, await _identity(app_sessions, keyring, "212"))

    pairing.invite_ttl = timedelta(hours=48)
    code = await pairing.create_invite(owner.farm_id, owner.user_id, owner.identity_id)
    worker = await pairing.accept_invite(code, await _identity(app_sessions, keyring, "213"))
    with pytest.raises(PairingError, match="exploitant"):
        await pairing.create_invite(worker.farm_id, worker.user_id, worker.identity_id)
    with pytest.raises(PairingError, match="plus valable"):
        await pairing.accept_invite("inconnu", await _identity(app_sessions, keyring, "214"))


# --- Telegram : /start, /inviter, /fourmy ---


def _handlers(pairing: PairingService, sessions: Sessions, keyring: Keyring) -> Handlers:
    assert pairing.fourmy is not None

    async def assistant(
        caller: Caller, farm: object, message: InboundMessage
    ) -> list[OutboundMessage]:
        return [OutboundMessage(text=f"Réponse à « {message.text} »")]

    async def bot() -> str:
        return "duke_test_bot"

    return Handlers(
        pairing,
        FarmContextService(sessions, keyring, None),  # type: ignore[arg-type]
        "https://aiffel.test",
        assistant,
        fourmy=FourmyMenu(pairing, pairing.fourmy, "https://aiffel.test"),
        bot_username=bot,
    )


async def test_owner_invites_and_the_worker_asks_a_first_question(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    owner = await _pair(pairing, await _identity(app_sessions, keyring, "301"))
    handlers = _handlers(pairing, app_sessions, keyring)
    dispatcher = Dispatcher(
        app_sessions, IdentityService(SALT, keyring), handlers.unpaired, handlers.paired
    )

    [invite] = await dispatcher.handle(_command("inviter", "301"))
    match = re.search(r"https://t\.me/duke_test_bot\?start=([\w-]+)", invite.text)
    assert match and "48 heures" in invite.text

    [welcome] = await dispatcher.handle(_start(match.group(1), chat="302"))
    assert "Bienvenue à la ferme GAEC des Essais" in welcome.text
    [answer] = await dispatcher.handle(
        _start(chat="302").model_copy(
            update={"kind": InboundKind.TEXT, "command": None, "text": "Mes parcelles ?"}
        )
    )
    assert answer.text == "Réponse à « Mes parcelles ? »"

    [refused] = await dispatcher.handle(_command("inviter", "302"))
    assert refused.text == INVITE_OWNER_ONLY
    [not_owner] = await dispatcher.handle(_command("fourmy", "302"))
    assert not_owner.text == OWNER_ONLY
    [menu] = await dispatcher.handle(_command("fourmy", "301"))
    assert "Ferme reliée à Fourmy" in menu.text and menu.buttons
    assert owner.farm_name in welcome.text


async def test_unknown_invite_code_is_answered(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring
) -> None:
    handlers = _handlers(pairing, app_sessions, keyring)
    dispatcher = Dispatcher(
        app_sessions, IdentityService(SALT, keyring), handlers.unpaired, handlers.paired
    )
    [reply] = await dispatcher.handle(_start("faux-code", chat="311"))
    assert "plus valable" in reply.text


# --- Pages web ---


async def _csrf(client: AsyncClient, path: str, code: str) -> str:
    page = await client.get(path, params={"c": code})
    assert page.status_code == 200, page.text
    match = re.search(r'name="csrf" value="([^"]+)"', page.text)
    assert match
    return match.group(1)


async def test_connect_page_relies_the_farm_with_fourmy(
    pairing: PairingService,
    app_sessions: Sessions,
    keyring: Keyring,
    capsys: pytest.CaptureFixture[str],
) -> None:
    notified: list[PairingResult] = []

    async def on_paired(result: PairingResult) -> None:
        notified.append(result)

    app = FastAPI()
    app.include_router(web_router(pairing, (), on_paired, secure_cookies=False))
    code = await pairing.create_code(await _identity(app_sessions, keyring, "401"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        page = await client.get("/connect", params={"c": code})
        assert "fmy_" in page.text and "Ancien raccordement" in page.text
        csrf = await _csrf(client, "/connect", code)
        form = {"c": code, "csrf": csrf, "kind": "fourmy", "url": "fourmy.test"}
        wrong = await client.post("/connect", data={**form, "key": "fmy_mauvaise_0123456789ab"})
        assert wrong.status_code == 422 and "fmy_mauvaise" not in wrong.text
        csrf = re.search(r'name="csrf" value="([^"]+)"', wrong.text).group(1)  # type: ignore[union-attr]
        done = await client.post("/connect", data={**form, "csrf": csrf, "key": FOURMY_KEY})
    assert done.status_code == 200 and "GAEC des Essais" in done.text
    assert FOURMY_KEY not in done.text
    assert len(notified) == 1 and notified[0].role == "owner"
    logs = capsys.readouterr()
    assert FOURMY_KEY not in logs.out + logs.err and "401" not in logs.out  # ni clé, ni chat_id


async def test_fourmy_page_changes_the_key_of_the_same_farm_only(
    pairing: PairingService, app_sessions: Sessions, keyring: Keyring, fake: FakeFourmy
) -> None:
    owner = await _pair(pairing, await _identity(app_sessions, keyring, "501"))
    assert pairing.fourmy is not None
    sent: list[str] = []

    async def notify(identity_id: uuid.UUID, message: str) -> None:
        sent.append(message)

    app = FastAPI()
    farms = FarmContextService(app_sessions, keyring, None)  # type: ignore[arg-type]
    app.include_router(fourmy_router(pairing, farms, pairing.fourmy, notify, secure_cookies=False))
    code = await pairing.create_code(owner.identity_id, PURPOSE_FOURMY)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        csrf = await _csrf(client, "/fourmy", code)
        done = await client.post(
            "/fourmy", data={"c": code, "csrf": csrf, "url": FOURMY_URL, "key": FOURMY_KEY}
        )
    assert done.status_code == 200 and sent and "GAEC des Essais" in sent[0]

    # Une clé d'une autre ferme Fourmy n'est jamais acceptée pour cette ferme.
    other = FakeFourmy(key=OTHER_KEY, farm_id="f-0002", farm_name="Autre GAEC")
    async with other.running():
        service = _fourmy(app_sessions, keyring, other)
        with pytest.raises(FourmyConnectError, match="autre ferme Fourmy"):
            await service.connect(owner.farm_id, owner.user_id, FOURMY_URL, SecretValue(OTHER_KEY))
