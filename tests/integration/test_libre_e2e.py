"""Mode libre de bout en bout (T3-4) : l'application telle que la lance ``compose.libre.yml``,
sans extension ni billing, contre un faux Fourmy, un faux Telegram et un modèle scripté.

Parcours : ``/start`` sur le webhook Telegram → lien de raccordement → page ``/connect`` avec une
clé Fourmy → confirmation sur Telegram → ``/ferme`` → ``/inviter`` → le salarié rejoint la ferme et
pose une question à Duke, qui lit Fourmy. Rien n'est appelé chez un service de facturation.
"""

import itertools
import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import aiffel.app.main as main
from aiffel.app.container import Services, build_services
from aiffel.channels.telegram.api import TelegramClient
from aiffel.settings import Settings
from aiffel.testing import Database
from aiffel.vault import SecretValue, generate_key
from tests.fake_fourmy import FOURMY_KEY, FOURMY_URL, FakeFourmy, public_dns
from tests.integration.test_orchestrator import ScriptedProvider, final, tool_turn

Sessions = async_sessionmaker[AsyncSession]
BOT_TOKEN = "123456:libre-e2e"
WEBHOOK_SECRET = "secret-du-webhook-libre-0123456789"
OWNER, WORKER = 70001, 70002
_update_ids = itertools.count(9_100_000)


@dataclass
class FakeTelegram:
    """API Bot factice : enregistre les messages envoyés, répond à ``getMe``."""

    sent: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        self.calls.append(method)
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"username": "duke_libre_bot"}})
        if method == "sendMessage":
            body = json.loads(request.content)
            self.sent.append((str(body["chat_id"]), body))
        return httpx.Response(200, json={"ok": True, "result": True})

    def last(self, chat: int) -> dict[str, Any]:
        return [body for chat_id, body in self.sent if chat_id == str(chat)][-1]


@dataclass
class Libre:
    client: AsyncClient
    services: Services
    telegram: FakeTelegram
    fourmy: FakeFourmy
    provider: ScriptedProvider

    async def say(self, chat: int, text_: str) -> dict[str, Any]:
        """Message Telegram reçu par le webhook, puis traité par le worker ; dernière réponse."""
        update = {
            "update_id": next(_update_ids),
            "message": {
                "message_id": 1,
                "date": 0,
                "chat": {"id": chat, "type": "private"},
                "from": {"id": chat, "is_bot": False, "first_name": "Libre"},
                "text": text_,
            },
        }
        response = await self.client.post(
            "/telegram/webhook",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": WEBHOOK_SECRET},
        )
        assert response.status_code == 200
        worker = self.services.worker()
        while await worker.run_once():
            pass
        return self.telegram.last(chat)


@pytest.fixture
async def libre(
    database: Database, owner_sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Libre]:
    async with owner_sessions() as session, session.begin():
        await session.execute(text("TRUNCATE aiffel.inbound_jobs"))
    settings = Settings(
        env="test",
        public_base_url="https://aiffel.test",
        database_url=SecretStr(database.app_url),
        master_key=SecretStr(generate_key()),
        hash_salt=SecretStr("sel-libre"),
        telegram_bot_token=SecretStr(BOT_TOKEN),
        telegram_webhook_secret=SecretStr(WEBHOOK_SECRET),
        anthropic_api_key=SecretStr("sk-ant-libre-factice"),
        stt_enabled=False,
    )
    # Ferme Fourmy propre à ce test : celles des autres tests ont une autre clé maître.
    telegram, fourmy = FakeTelegram(), FakeFourmy(farm_id="f-libre-e2e")
    provider = ScriptedProvider()
    built: list[Services] = []

    def assemble(config: Settings | None = None) -> Services:
        services = build_services(config)
        assert services.fourmy is not None and services.llm is not None
        # Seuls les accès sortants sont remplacés : Fourmy, Telegram et le modèle.
        services.fourmy.http_factory = fourmy.http
        services.fourmy.resolve = public_dns
        services.telegram = TelegramClient(
            SecretValue(BOT_TOKEN), transport=httpx.MockTransport(telegram.handler)
        )
        monkeypatch.setattr(services.llm, "_build", lambda *_args: provider)
        built.append(services)
        return services

    monkeypatch.setattr(main, "build_services", assemble)
    app = main.create_app(settings)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://aiffel.test") as c:
        yield Libre(c, built[0], telegram, fourmy, provider)
    await built[0].aclose()


async def test_a_farm_is_installed_used_and_shared_without_billing(libre: Libre) -> None:
    assert libre.services.extensions == []  # aucune extension : ni billing, ni démo

    welcome = await libre.say(OWNER, "/start")
    link = welcome["reply_markup"]["inline_keyboard"][0][0]["url"]
    assert link.startswith("https://aiffel.test/connect?c=")

    page = await libre.client.get(link.removeprefix("https://aiffel.test"))
    assert page.status_code == 200 and "Fourmy" in page.text and "kylibre" not in page.text
    code = link.split("c=", 1)[1]
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)  # type: ignore[union-attr]
    done = await libre.client.post(
        "/connect", data={"c": code, "csrf": csrf, "url": FOURMY_URL, "key": FOURMY_KEY}
    )
    assert done.status_code == 200 and "GAEC des Essais" in done.text
    confirmed = libre.telegram.last(OWNER)["text"]
    assert "Connecté à la ferme GAEC des Essais" in confirmed and "/inviter" in confirmed

    farm = await libre.say(OWNER, "/ferme")
    assert "• Grands Champs" in farm["text"] and "Source : Fourmy" in farm["text"]

    invite = await libre.say(OWNER, "/inviter")
    start = re.search(r"https://t\.me/duke_libre_bot\?start=([\w-]+)", invite["text"])
    assert start is not None
    joined = await libre.say(WORKER, f"/start {start.group(1)}")
    assert "GAEC des Essais" in joined["text"]

    libre.provider.script = [
        tool_turn(("fourmy_parcelles", {"recherche": "Petit"})),
        final("Le Petit champ fait 4,2 ha.\nSource : Fourmy"),
    ]
    answer = await libre.say(WORKER, "Combien fait le Petit champ ?")
    assert answer["text"] == "Le Petit champ fait 4,2 ha.\nSource : Fourmy"
    tools = {t["name"] for t in libre.provider.calls[0]["tools"]}
    assert "fourmy_parcelles" in tools and not {n for n in tools if n.startswith("lyvre_")}
    assert FOURMY_KEY not in libre.provider.everything_sent()
    assert ("parcelles", {"recherche": "Petit"}) in libre.fourmy.calls
    outgoing = set(libre.telegram.calls) - {"getMe", "sendMessage", "sendChatAction"}
    assert not outgoing  # aucun autre appel sortant vers Telegram
