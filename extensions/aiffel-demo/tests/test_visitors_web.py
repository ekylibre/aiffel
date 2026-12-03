"""Visiteurs de la démo (Telegram et web) par le vrai répartiteur, cookie signé, fil public."""

import uuid
from pathlib import Path
from typing import Any

import httpx
from aiffel_demo.bundle import read_bundle
from aiffel_demo.journal import DemoState
from aiffel_demo.load import load_demo
from aiffel_demo.visitors import NOT_READY, RETENTION, Visitors
from aiffel_demo.web import COOKIE, Limiter, Signer, web_router
from bundles import FARM_ID, write_bundle
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.channels.base import InboundKind, InboundMessage, OutboundMessage
from aiffel.channels.dispatcher import Caller, Dispatcher
from aiffel.channels.handlers import Handlers
from aiffel.channels.identity import IdentityService
from aiffel.db.models import ChannelIdentity, Membership
from aiffel.db.session import farm_session, global_session
from aiffel.extensions import Extension
from aiffel.farm_context import FarmContextService, FarmRef
from aiffel.vault import Keyring, SecretValue

Sessions = async_sessionmaker[AsyncSession]
FARM = uuid.UUID(FARM_ID)


def _message(channel: str, who: str, **fields: Any) -> InboundMessage:
    return InboundMessage(channel=channel, external_user_id=who, external_chat_id=who, **fields)


async def test_visitors_are_enrolled_warned_then_answered_and_reset(
    app_sessions: Sessions, keyring: Keyring, tmp_path: Path
) -> None:
    async with global_session(app_sessions) as session:  # base partagée entre les tests
        await session.execute(text("DELETE FROM aiffel.demo_state"))
    state = DemoState(app_sessions)
    visitors = Visitors(app_sessions, state, contact="demo@example.org")
    asked: list[tuple[Caller, FarmRef, str | None]] = []

    async def assistant(
        caller: Caller, farm: FarmRef, message: InboundMessage
    ) -> list[OutboundMessage]:
        asked.append((caller, farm, message.text))
        return [OutboundMessage(text="Du blé tendre.")]

    async with httpx.AsyncClient() as http:
        handlers = Handlers(
            None,  # type: ignore[arg-type]  # jamais d'appairage pour la démo
            FarmContextService(app_sessions, keyring, http),
            "https://demo.aiffel.org",
            assistant,
            extensions=[Extension(name="demo", on_unpaired=visitors.on_unpaired)],
        )
        dispatcher = Dispatcher(
            app_sessions,
            IdentityService(SecretValue("sel"), keyring),
            handlers.unpaired,
            handlers.paired,
        )
        who = f"tg-{uuid.uuid4()}"
        # Démo pas encore chargée : rien n'est créé.
        [early] = await dispatcher.handle(
            _message("telegram", who, kind=InboundKind.TEXT, text="?")
        )
        assert early.text == NOT_READY

        await load_demo(app_sessions, keyring, state, read_bundle(write_bundle(tmp_path)))
        [warned] = await dispatcher.handle(
            _message("telegram", who, kind=InboundKind.TEXT, text="Qu'a-t-on semé ?")
        )
        assert RETENTION in warned.text and "demo@example.org" in warned.text
        assert "Bonjour, je suis Duke." in warned.text and not asked  # question non traitée

        [answer] = await dispatcher.handle(
            _message("telegram", who, kind=InboundKind.TEXT, text="Qu'a-t-on semé ?")
        )
        assert answer.text == "Du blé tendre."
        [(caller, farm, question)] = asked
        assert (farm.farm_id, farm.role, question) == (FARM, "worker", "Qu'a-t-on semé ?")
        [start] = await dispatcher.handle(
            _message("telegram", who, kind=InboundKind.COMMAND, command="start")
        )
        assert "GAEC JOULIN" in start.text and not start.buttons  # pas de lien d'appairage

        async with farm_session(app_sessions, FARM) as session:
            member = await session.scalar(
                select(Membership).where(Membership.user_id == caller.user_id)
            )
        assert member is not None and member.role == "worker" and not member.can_validate

        # Rechargement : visiteur et identité supprimés, l'avertissement revient.
        await load_demo(app_sessions, keyring, state, read_bundle(tmp_path))
        async with global_session(app_sessions) as session:
            identities = await session.scalar(
                select(func.count())
                .select_from(ChannelIdentity)
                .where(ChannelIdentity.user_id == caller.user_id)
            )
            left = await session.scalar(text("SELECT count(*) FROM aiffel.demo_visitors"))
        assert identities == 0 and left == 0
        [again] = await dispatcher.handle(
            _message("telegram", who, kind=InboundKind.TEXT, text="Et le maïs ?")
        )
        assert RETENTION in again.text


def test_signed_cookie_and_limits() -> None:
    signer = Signer(b"cle")
    assert signer.unsign(signer.sign("abc")) == "abc"
    assert signer.unsign("abc.000") is None and signer.unsign(None) is None
    assert Signer(b"autre").unsign(signer.sign("abc")) is None
    limiter = Limiter(hourly=2)
    assert limiter.acquire("v") is None
    assert limiter.acquire("v") is not None  # une question à la fois
    limiter.release("v")
    assert limiter.acquire("v") is None
    limiter.release("v")
    assert "heure" in (limiter.acquire("v") or "")


async def test_web_chat_routes(app_sessions: Sessions) -> None:
    sent: list[InboundMessage] = []

    async def dispatch(message: InboundMessage) -> list[OutboundMessage]:
        sent.append(message)
        return [OutboundMessage(text=f"écho : {message.text or message.command}")]

    async with global_session(app_sessions) as session:
        await session.execute(
            text(
                "INSERT INTO aiffel.demo_turns (id, at, channel, visitor, question, answer, model, "
                "outcome) VALUES (:id, now(), 'telegram', 'abcdef0123456789', 'Q ?', 'R.', 'm', "
                "'ok')"
            ),
            {"id": uuid.uuid4()},
        )
    app = FastAPI()
    app.include_router(web_router(app_sessions, dispatch, b"cle", hourly=5, secure=False))
    client = TestClient(app)

    assert client.get("/demo").status_code == 200
    assert client.post("/demo/api/start").status_code == 400  # sans X-Demo
    assert (
        client.post("/demo/api/messages", json={"text": "?"}, headers={"X-Demo": "1"}).status_code
        == 401
    )  # sans cookie
    started = client.post("/demo/api/start", headers={"X-Demo": "1"})
    assert started.status_code == 200 and COOKIE in client.cookies
    asked = client.post(
        "/demo/api/messages", json={"text": " Mes parcelles ? "}, headers={"X-Demo": "1"}
    )
    assert asked.json()["replies"][0]["text"] == "écho : Mes parcelles ?"
    assert [m.channel for m in sent] == ["web", "web"]
    assert sent[0].external_user_id == sent[1].external_user_id
    assert (
        client.post(
            "/demo/api/messages", json={"text": "x" * 2001}, headers={"X-Demo": "1"}
        ).status_code
        == 422
    )
    feed = client.get("/demo/api/feed").json()["items"]
    assert any(i["visitor"] == "Visiteur abcd" and i["question"] == "Q ?" for i in feed)
