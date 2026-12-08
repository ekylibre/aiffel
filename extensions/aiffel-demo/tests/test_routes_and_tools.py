"""Routes d'administration et outils Lyvre de la démo (ouverts aux visiteurs salariés)."""

import uuid
from datetime import date
from typing import Any

from aiffel_demo.lyvre import lyvre_demo_tools
from aiffel_demo.routes import admin_router
from aiffel_demo.service import ReloadStatus
from aiffel_demo.settings import DemoSettings
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from aiffel.tools.catalog import phase1_tools
from aiffel.tools.registry import ToolContext, ToolGateway

TOKEN = "t" * 40
DEMO = uuid.uuid4()


class FakeService:
    def __init__(self, token: str | None) -> None:
        self.settings = DemoSettings(aiffel_demo_admin_token=SecretStr(token) if token else None)
        self.status = ReloadStatus()
        self.refs: list[str] = []

    def start(self, ref: str = "latest", path: Any = None) -> None:
        self.refs.append(ref)
        self.status = ReloadStatus("running", ref)


def _client(service: FakeService) -> TestClient:
    app = FastAPI()
    app.include_router(admin_router(service))  # type: ignore[arg-type]
    return TestClient(app)


def test_admin_routes_need_a_long_token() -> None:
    assert _client(FakeService(None)).post("/demo/reload").status_code == 404
    assert _client(FakeService("court")).get("/demo/status").status_code == 404
    service = FakeService(TOKEN)
    client = _client(service)
    assert client.post("/demo/reload", headers={"Authorization": "Bearer non"}).status_code == 401
    auth = {"Authorization": f"Bearer {TOKEN}"}
    reply = client.post("/demo/reload", json={"ref": "2026.12.0"}, headers=auth)
    assert reply.status_code == 202 and reply.json()["state"] == "running"
    client.post("/demo/reload", json={"ref": "../x"}, headers=auth)
    assert service.refs == ["2026.12.0", "latest"]
    assert client.get("/demo/status", headers=auth).json()["ref"] == "latest"


async def test_demo_lyvre_tools_replace_the_core_ones_for_visitors() -> None:
    calls: list[str] = []

    async def lyvre(name: str, args: dict[str, Any]) -> Any:
        calls.append(name)
        return {"structure": {"name": "GAEC JOULIN"}}

    async def demo() -> uuid.UUID:
        return DEMO

    # Même composition que le conteneur : outils du cœur, puis ceux des extensions.
    gateway = ToolGateway([*phase1_tools(), *lyvre_demo_tools(lyvre, demo)])
    worker = ToolContext(
        farm_id=DEMO,
        farm_name="GAEC JOULIN",
        role="worker",
        user_id=uuid.uuid4(),
        today=date(2026, 12, 3),
    )
    assert "lyvre_get_context" in {t.name for t in gateway.available(worker)}
    result = await gateway.execute(worker, "lyvre_get_context", {})
    assert not result.is_error and calls == ["get_context"]
    worker.farm_id = uuid.uuid4()
    other = await gateway.execute(worker, "lyvre_get_context", {})
    assert other.is_error and "démonstration" in other.content


async def test_the_demo_has_no_lyvre_draft() -> None:
    """F5 : la démo lit la compta ; aucun brouillon, ni par ses outils ni par ceux du cœur."""
    from aiffel.connectors.lyvre.client import DRAFT_TOOLS, READ_TOOLS

    async def lyvre(name: str, args: dict[str, Any]) -> Any:
        return {}

    async def demo() -> uuid.UUID:
        return DEMO

    names = {t.name.removeprefix("lyvre_") for t in lyvre_demo_tools(lyvre, demo)}
    assert names == READ_TOOLS and not names & DRAFT_TOOLS
    gateway = ToolGateway([*phase1_tools(), *lyvre_demo_tools(lyvre, demo)])
    visitor = ToolContext(
        farm_id=DEMO,
        farm_name="GAEC JOULIN",
        role="worker",
        user_id=uuid.uuid4(),
        today=date(2026, 12, 3),
        photos=[b"\xff\xd8x"],
    )
    available = {t.name for t in gateway.available(visitor)}
    assert not {n for n in available if "create" in n or "attach" in n or "joindre" in n}
