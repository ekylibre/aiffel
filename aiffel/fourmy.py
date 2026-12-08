"""Raccordement d'une ferme à Fourmy (gestion agricole) par une clé ``fmy_…`` (T2, ADR-13).

- Une connexion par ferme (``connections.connector = 'fourmy'``) : adresse de l'installation, clé
  chiffrée dans le coffre (``fourmy_api_key``), ``tenant`` = identifiant de la ferme dans Fourmy,
  ``scopes`` = outils que Fourmy expose à cette clé (relevés au raccordement).
- La clé est vérifiée chez Fourmy avant d'être enregistrée ; elle n'ouvre qu'une ferme.
- Les rôles restent ceux d'Aiffel : Fourmy ne voit qu'un accès par ferme.
- Une clé refusée pendant un tour (401) passe la connexion en ``needs_reconnect``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import cast

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.connectors.fourmy.client import (
    DEPOSIT_TOOLS,
    KEY_PREFIX,
    FourmyAccount,
    FourmyError,
    FourmyMcp,
    HttpFactory,
    Resolver,
    default_http,
    parse_base_url,
    resolve_host,
)
from aiffel.db import audit
from aiffel.db.models import Connection
from aiffel.db.session import farm_session, global_session
from aiffel.vault import Keyring, SecretStore, SecretValue

CONNECTOR = "fourmy"
SECRET_API_KEY = "fourmy_api_key"  # noqa: S105 (nom du type de secret)


class FourmyConnectError(Exception):
    """Message destiné à l'exploitant, sans la clé."""


@dataclass(frozen=True)
class FourmyStatus:
    connection_id: uuid.UUID
    status: str  # active | needs_reconnect | revoked
    base_url: str
    tools: frozenset[str]


@dataclass(frozen=True)
class FourmyAccess:
    connection_id: uuid.UUID
    client: FourmyMcp
    tools: frozenset[str]


@dataclass
class FourmyService:
    sessions: async_sessionmaker[AsyncSession]
    keyring: Keyring
    # Domaines acceptés ; vide : toute adresse publique (mode libre).
    allowed_domains: tuple[str, ...] = ()
    http_factory: HttpFactory = default_http
    resolve: Resolver = resolve_host

    def client(self, base_url: str, key: SecretValue) -> FourmyMcp:
        return FourmyMcp(base_url, key, http_factory=self.http_factory)

    async def check(self, base_url: str, key: SecretValue) -> tuple[str, FourmyAccount]:
        """Adresse normalisée et ce que la clé ouvre ; rien n'est enregistré."""
        try:
            url = await parse_base_url(base_url, self.allowed_domains, self.resolve)
        except FourmyError as exc:
            raise FourmyConnectError(str(exc)) from None
        if not key.reveal().startswith(KEY_PREFIX) or len(key.reveal()) < 20:
            raise FourmyConnectError("Ce n'est pas une clé Fourmy (elle commence par « fmy_ »).")
        try:
            account = await self.client(url, key).account()
        except FourmyError as exc:
            raise FourmyConnectError(str(exc)) from None
        # Suivre ou déposer des propositions ne suffit pas : il faut au moins un module lu.
        if not account.tools - DEPOSIT_TOOLS - {"etat_propositions"}:
            raise FourmyConnectError(
                "Cette clé n'ouvre aucun module lisible par Aiffel : ouvrez au moins le "
                "Parcellaire en lecture dans Fourmy (Ma ferme, puis Accès externes)."
            )
        return url, account

    async def connect(
        self, farm_id: uuid.UUID, user_id: uuid.UUID, base_url: str, key: SecretValue
    ) -> FourmyAccount:
        """Vérifie la clé chez Fourmy puis l'enregistre ; remplace une connexion existante.

        La nouvelle clé doit ouvrir la même ferme Fourmy que l'ancienne, et cette ferme Fourmy ne
        doit pas être reliée à une autre ferme d'Aiffel.
        """
        url, account = await self.check(base_url, key)
        other = await self.farm_of(url, account.farm_id)
        if other is not None and other != farm_id:
            raise FourmyConnectError(
                f"La ferme Fourmy « {account.farm_name} » est déjà reliée à une autre ferme "
                "d'Aiffel."
            )
        async with farm_session(self.sessions, farm_id) as session:
            existing = await self._connection(session)
            if existing is not None and existing.tenant not in (None, account.farm_id):
                raise FourmyConnectError(
                    f"Cette clé ouvre une autre ferme Fourmy (« {account.farm_name} ») : créez la "
                    "clé dans la ferme déjà reliée à Aiffel."
                )
            await self.store(session, farm_id, user_id, url, key, account)
        return account

    async def farm_of(self, base_url: str, fourmy_farm_id: str) -> uuid.UUID | None:
        """Ferme d'Aiffel déjà reliée à cette ferme Fourmy (seule lecture inter-fermes)."""
        async with global_session(self.sessions) as session:
            found = await session.scalar(
                text("SELECT aiffel.farm_of_instance(:c, :u, :t)"),
                {"c": CONNECTOR, "u": base_url, "t": fourmy_farm_id},
            )
        return cast(uuid.UUID | None, found)

    async def store(
        self,
        session: AsyncSession,
        farm_id: uuid.UUID,
        user_id: uuid.UUID,
        url: str,
        key: SecretValue,
        account: FourmyAccount,
    ) -> Connection:
        """Enregistre une clé déjà vérifiée, dans la transaction de l'appelant (appairage)."""
        connection = await self._connection(session)
        if connection is None:
            connection = Connection(farm_id=farm_id, user_id=user_id, connector=CONNECTOR)
            session.add(connection)
        connection.user_id, connection.base_url = user_id, url
        connection.tenant, connection.scopes = account.farm_id, sorted(account.tools)
        connection.status = "active"
        await session.flush()
        await SecretStore(self.keyring).put(session, farm_id, connection.id, SECRET_API_KEY, key)
        await audit.append(
            session,
            farm_id,
            "connection.created",
            actor_user_id=user_id,
            target=f"{CONNECTOR}:{account.farm_id}",
            details={"modules": list(account.modules), "tools": sorted(account.tools)},
        )
        return connection

    async def status(self, farm_id: uuid.UUID) -> FourmyStatus | None:
        async with farm_session(self.sessions, farm_id) as session:
            connection = await self._connection(session)
        if connection is None:
            return None
        return FourmyStatus(
            connection.id,
            connection.status,
            connection.base_url,
            frozenset(connection.scopes or ()),
        )

    async def access(self, farm_id: uuid.UUID) -> FourmyAccess | None:
        """Client Fourmy de la ferme si la connexion est active ; la clé est déchiffrée ici."""
        async with farm_session(self.sessions, farm_id) as session:
            connection = await self._connection(session)
            if connection is None or connection.status != "active":
                return None
            key = await SecretStore(self.keyring).get(
                session, farm_id, connection.id, SECRET_API_KEY
            )
            if key is None:
                return None
            return FourmyAccess(
                connection.id,
                self.client(connection.base_url, key),
                frozenset(connection.scopes or ()),
            )

    async def mark_needs_reconnect(
        self, farm_id: uuid.UUID, connection_id: uuid.UUID, user_id: uuid.UUID
    ) -> None:
        async with farm_session(self.sessions, farm_id) as session:
            connection = await session.get(Connection, connection_id)
            if connection is not None and connection.status == "active":
                connection.status = "needs_reconnect"
                await audit.append(
                    session,
                    farm_id,
                    "connection.needs_reconnect",
                    actor_user_id=user_id,
                    target=f"{CONNECTOR}:{connection.tenant}",
                )

    @staticmethod
    async def _connection(session: AsyncSession) -> Connection | None:
        return cast(
            Connection | None,
            await session.scalar(select(Connection).where(Connection.connector == CONNECTOR)),
        )
