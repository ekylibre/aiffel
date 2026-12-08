"""Faux Fourmy : un vrai serveur MCP (SDK ``mcp``) servi en mémoire par ``httpx2.ASGITransport``.

Comme Fourmy, il n'expose que les outils des modules ouverts à la clé, refuse une clé inconnue
par un HTTP 401 sur toute la requête, et répond aux refus métier par un résultat d'outil en erreur.

    fake = FakeFourmy(modules={"parcels"})
    async with fake.running():
        client = FourmyMcp("https://fourmy.test", SecretValue(FOURMY_KEY), http_factory=fake.http)
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx2
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

FOURMY_KEY = "fmy_test_0123456789abcdefghij"
FOURMY_URL = "https://fourmy.test"
PARCELS = [
    {"id": "p-1", "nom": "Petit champ", "surface_ha": 4.2, "ilot_pac": "12", "activites": ["Blé"]},
    {"id": "p-2", "nom": "Grands Champs", "surface_ha": 18.5, "ilot_pac": "7", "activites": []},
]
# Module de chaque outil servi par le faux (comme Fourmy, par module ouvert).
TOOL_MODULES = {
    "parcelles": "parcels",
    "fiche_parcelle": "parcels",
    "assolement": "parcels",
    "interventions_periode": "interventions",
    "stock": "stocks",
}

_UNAUTHORIZED = (
    b'{"jsonrpc":"2.0","error":{"code":-32001,"message":"Connexion requise."},"id":null}'
)


@dataclass
class FakeFourmy:
    key: str = FOURMY_KEY
    farm_id: str = "f-0001"
    farm_name: str = "GAEC des Essais"
    modules: set[str] = field(default_factory=lambda: {"parcels", "interventions"})
    farms: int = 1
    revoked: bool = False
    # Nombre d'appels d'outil qui répondront « Trop d'appels » (429 de l'API, comme Fourmy).
    rate_limited: int = 0
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    api_keys: list[str] = field(default_factory=list)
    _app: Any = None

    def _server(self) -> MCPServer:
        server = MCPServer("fourmy")
        open_tools = {t for t, m in TOOL_MODULES.items() if m in self.modules}

        @server.tool(name="fermes", description="Fermes accessibles.")
        async def fermes() -> dict[str, Any]:
            self.calls.append(("fermes", {}))
            items = [
                {
                    "id": f"{self.farm_id}-{i}" if i else self.farm_id,
                    "nom": self.farm_name,
                    "modules": sorted(self.modules),
                }
                for i in range(self.farms)
            ]
            return {"fermes": items}

        if "parcelles" in open_tools:

            @server.tool(name="parcelles", description="Parcelles.")
            async def parcelles(
                recherche: str | None = None, curseur: str | None = None
            ) -> dict[str, Any]:
                self.calls.append(("parcelles", {"recherche": recherche}))
                wanted = (recherche or "").lower()
                rows = [p for p in PARCELS if wanted in str(p["nom"]).lower()]
                return {"parcelles": rows, "total": len(rows), "curseur_suivant": None}

        if "fiche_parcelle" in open_tools:

            @server.tool(name="fiche_parcelle", description="Fiche d'une parcelle.")
            async def fiche_parcelle(parcelle: str) -> dict[str, Any]:
                self.calls.append(("fiche_parcelle", {"parcelle": parcelle}))
                for p in PARCELS:
                    if str(p["nom"]).lower() == parcelle.lower():
                        return {"parcelle": p, "culture": "Blé tendre"}
                raise ToolError(f"Parcelle « {parcelle} » introuvable.")

        if "assolement" in open_tools:

            @server.tool(name="assolement", description="Assolement.")
            async def assolement(campagne: int | None = None) -> dict[str, Any]:
                self.calls.append(("assolement", {"campagne": campagne}))
                return {"cultures": [{"culture": "Blé tendre", "surface_ha": 4.2}]}

        if "stock" in open_tools:

            @server.tool(name="stock", description="Stock.")
            async def stock(recherche: str | None = None) -> dict[str, Any]:
                self.calls.append(("stock", {"recherche": recherche}))
                if self.rate_limited > 0:
                    self.rate_limited -= 1
                    raise ToolError("Trop d'appels : réessayez dans une minute.")
                return {"articles": [{"nom": "Ammonitrate 27", "quantite": 3.5, "unite": "t"}]}

        return server

    @asynccontextmanager
    async def running(self) -> AsyncIterator[FakeFourmy]:
        server = self._server()
        app = server.streamable_http_app(
            stateless_http=True,
            json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )

        async def guarded(scope: Any, receive: Any, send: Any) -> None:
            if scope["type"] == "http":
                key = dict(scope["headers"]).get(b"x-api-key", b"").decode()
                self.api_keys.append(key)
                if self.revoked or key != self.key:
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 401,
                            "headers": [(b"content-type", b"application/json")],
                        }
                    )
                    await send({"type": "http.response.body", "body": _UNAUTHORIZED})
                    return
            await app(scope, receive, send)

        self._app = guarded
        async with server.session_manager.run():
            yield self
        self._app = None

    def http(self, headers: dict[str, str]) -> httpx2.AsyncClient:
        """Fabrique ``http_factory`` de :class:`FourmyMcp` : le transport mène au faux."""
        if self._app is None:
            raise RuntimeError("FakeFourmy.running() n'est pas ouvert")
        return httpx2.AsyncClient(transport=httpx2.ASGITransport(app=self._app), headers=headers)


async def public_dns(host: str) -> list[str]:
    """Résolution factice : tout hôte de test désigne une adresse publique."""
    return ["93.184.215.14"]
