"""Connecteur Fourmy (F1) : clé par ferme chiffrée, tour d'agent, clé refusée, vrai Postgres."""

import pytest
from sqlalchemy import select

from aiffel.channels.base import InboundKind
from aiffel.db.models import AuditLog, Connection, Secret
from aiffel.db.session import farm_session
from aiffel.fourmy import FourmyConnectError, FourmyService
from aiffel.memory import MemoryService
from aiffel.orchestrator.agent import FOURMY_RECONNECT, FOURMY_RECONNECT_WORKER
from aiffel.testing import create_farm
from aiffel.vault import SecretValue
from tests.fake_fourmy import FOURMY_KEY, FOURMY_URL, FakeFourmy, public_dns
from tests.integration import test_farm_llm
from tests.integration.test_farm_llm import Env, _caller, _farm, _msg
from tests.integration.test_orchestrator import ScriptedProvider, _orchestrator, final, tool_turn

# Fixture ``env`` (exploitant et salarié d'une même ferme) partagée avec les tests de /modele.
env = test_farm_llm.env


def _service(env: Env, fake: FakeFourmy) -> FourmyService:
    return FourmyService(
        env.sessions, env.farms.keyring, http_factory=fake.http, resolve=public_dns
    )


async def _connect(env: Env, fourmy: FourmyService) -> None:
    await fourmy.connect(env.owner.farm_id, env.owner.user_id, FOURMY_URL, SecretValue(FOURMY_KEY))


async def test_connect_stores_the_key_encrypted_with_the_open_tools(env: Env) -> None:
    fake = FakeFourmy(modules={"parcels", "stocks"})
    farm_id, user_id = env.owner.farm_id, env.owner.user_id
    async with fake.running():
        fourmy = _service(env, fake)
        account = await fourmy.connect(farm_id, user_id, "fourmy.test", SecretValue(FOURMY_KEY))
        assert account.farm_name == "GAEC des Essais"

        async with farm_session(env.sessions, farm_id) as session:
            connection = (
                await session.scalars(select(Connection).where(Connection.connector == "fourmy"))
            ).one()
            assert connection.base_url == FOURMY_URL and connection.tenant == "f-0001"
            assert connection.scopes == ["assolement", "fiche_parcelle", "parcelles", "stock"]
            secret = (
                await session.scalars(select(Secret).where(Secret.connection_id == connection.id))
            ).one()
            assert FOURMY_KEY.encode() not in secret.ciphertext
            audit = (
                await session.scalars(
                    select(AuditLog)
                    .where(
                        AuditLog.action == "connection.created",
                        AuditLog.target == "fourmy:f-0001",
                    )
                    .order_by(AuditLog.id.desc())
                    .limit(1)  # le premier est celui de l'appairage de la ferme
                )
            ).one()
            assert FOURMY_KEY not in str(audit.details)

        access = await fourmy.access(farm_id)
        assert access is not None and "stock" in access.tools
        stock = await access.client.call("stock", {})
        assert stock["articles"][0]["nom"] == "Ammonitrate 27"


@pytest.mark.parametrize(
    ("url", "key", "fake", "message"),
    [
        (FOURMY_URL, "sk-pas-fourmy-0123456789", FakeFourmy(), "commence par « fmy_ »"),
        ("http://fourmy.test", FOURMY_KEY, FakeFourmy(), "Adresse Fourmy"),
        (FOURMY_URL, FOURMY_KEY, FakeFourmy(revoked=True), "/fourmy"),
        (FOURMY_URL, FOURMY_KEY, FakeFourmy(modules=set()), "aucun module"),
    ],
)
async def test_connect_refuses_bad_keys_and_addresses(
    env: Env, url: str, key: str, fake: FakeFourmy, message: str
) -> None:
    async with fake.running():
        fourmy = _service(env, fake)
        with pytest.raises(FourmyConnectError, match=message) as refused:
            await fourmy.connect(env.owner.farm_id, env.owner.user_id, url, SecretValue(key))
    assert key not in str(refused.value)
    assert await fourmy.status(env.owner.farm_id) is None


async def test_agent_reads_fourmy_and_never_sees_the_key(env: Env) -> None:
    fake = FakeFourmy(modules={"parcels"})
    async with fake.running():
        fourmy = _service(env, fake)
        await _connect(env, fourmy)
        provider = ScriptedProvider(
            tool_turn(("fourmy_parcelles", {"recherche": "Petit"})),
            final("Le Petit champ fait 4,2 ha."),
        )
        [answer] = await _orchestrator(env.sessions, env.farms, provider, fourmy=fourmy).run_turn(
            _caller(env.worker), _farm(env.worker), _msg(kind=InboundKind.TEXT, text="Petit ?")
        )
    assert answer.text == "Le Petit champ fait 4,2 ha."
    tool_names = {t["name"] for t in provider.calls[0]["tools"]}
    assert {"fourmy_parcelles", "fourmy_assolement"} <= tool_names
    assert "fourmy_stock" not in tool_names  # module Stocks fermé à la clé
    assert "Fourmy (gestion de la ferme) : connecté" in provider.calls[0]["system"].volatile
    assert ("parcelles", {"recherche": "Petit"}) in fake.calls
    assert FOURMY_KEY not in provider.everything_sent()


@pytest.mark.parametrize("who", ["owner", "worker"])
async def test_revoked_key_during_a_turn_asks_to_reconnect(env: Env, who: str) -> None:
    member = env.owner if who == "owner" else env.worker
    fake = FakeFourmy()
    async with fake.running():
        fourmy = _service(env, fake)
        await _connect(env, fourmy)
        fake.revoked = True
        provider = ScriptedProvider(
            tool_turn(("fourmy_parcelles", {})), final("Fourmy refuse l'accès.")
        )
        [answer, reconnect] = await _orchestrator(
            env.sessions, env.farms, provider, fourmy=fourmy
        ).run_turn(_caller(member), _farm(member), _msg(kind=InboundKind.TEXT, text="Parcelles ?"))
    assert answer.text == "Fourmy refuse l'accès."
    assert reconnect.text == (FOURMY_RECONNECT if who == "owner" else FOURMY_RECONNECT_WORKER)
    status = await fourmy.status(env.owner.farm_id)
    assert status is not None and status.status == "needs_reconnect"
    assert await fourmy.access(env.owner.farm_id) is None


async def test_alias_is_checked_against_fourmy(env: Env) -> None:
    fake = FakeFourmy(modules={"parcels"})
    async with fake.running():
        fourmy = _service(env, fake)
        await _connect(env, fourmy)
        provider = ScriptedProvider(
            tool_turn(
                ("memoire_proposer_alias", {"nom_usuel": "le haut", "parcelle": "petit champ"})
            ),
            final("Je vous propose de retenir ce nom."),
        )
        replies = await _orchestrator(
            env.sessions, env.farms, provider, fourmy=fourmy, memory=MemoryService(env.sessions)
        ).run_turn(_caller(env.owner), _farm(env.owner), _msg(kind=InboundKind.TEXT, text="Haut"))
    assert ("parcelles", {"recherche": "petit champ"}) in fake.calls
    assert any("Petit champ" in r.text for r in replies)


async def test_a_farm_never_reads_the_fourmy_connection_of_another(env: Env) -> None:
    fake = FakeFourmy()
    other = await create_farm(env.sessions, env.farms.keyring, "Autre ferme")
    async with fake.running():
        fourmy = _service(env, fake)
        await _connect(env, fourmy)
        assert await fourmy.access(other) is None
        assert await fourmy.status(other) is None
