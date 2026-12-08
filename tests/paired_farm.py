"""Ferme appairée par Fourmy pour les tests d'intégration : l'exploitant relie la ferme avec une
clé ``fmy_…`` (faux Fourmy), puis un salarié la rejoint par une invitation (``/inviter``)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.channels.identity import IdentityService
from aiffel.db.session import global_session
from aiffel.fourmy import FourmyService
from aiffel.pairing import PairingResult, PairingService
from aiffel.vault import Keyring, SecretValue
from tests.fake_fourmy import FOURMY_KEY, FOURMY_URL, FakeFourmy, public_dns

Sessions = async_sessionmaker[AsyncSession]
SALT = SecretValue("sel")


def fourmy_service(sessions: Sessions, keyring: Keyring, fake: FakeFourmy) -> FourmyService:
    return FourmyService(sessions, keyring, http_factory=fake.http, resolve=public_dns)


@dataclass
class PairedFarm:
    owner: PairingResult
    worker: PairingResult | None
    pairing: PairingService
    fourmy: FourmyService
    fake: FakeFourmy


async def identity(sessions: Sessions, keyring: Keyring, chat: str) -> uuid.UUID:
    async with global_session(sessions) as session:
        return (await IdentityService(SALT, keyring).resolve(session, "telegram", chat)).id


async def pair_farm(
    sessions: Sessions,
    keyring: Keyring,
    *,
    owner_chat: str = "4242",
    worker_chat: str | None = None,
    fake: FakeFourmy | None = None,
    ttl: timedelta = timedelta(minutes=15),
) -> PairedFarm:
    """Exploitant appairé par Fourmy ; salarié invité si ``worker_chat`` est donné."""
    fake = fake or FakeFourmy()
    fourmy = fourmy_service(sessions, keyring, fake)
    pairing = PairingService(sessions, keyring, ttl, fourmy=fourmy)
    code = await pairing.create_code(await identity(sessions, keyring, owner_chat))
    owner = await pairing.complete_fourmy(code, FOURMY_URL, SecretValue(FOURMY_KEY))
    worker = None
    if worker_chat is not None:
        invite = await pairing.create_invite(owner.farm_id, owner.user_id, owner.identity_id)
        worker = await pairing.accept_invite(invite, await identity(sessions, keyring, worker_chat))
    return PairedFarm(owner, worker, pairing, fourmy, fake)
