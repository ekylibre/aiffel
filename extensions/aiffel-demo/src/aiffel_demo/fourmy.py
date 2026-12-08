"""Outils Fourmy de Duke : client MCP de la démo (modèle : ``LexiconClient``) et ``ToolSpec``.

Une seule ferme, celle de la démo : la clé de Duke vient de l'environnement, n'est jamais montrée
au modèle, et les outils ne répondent que pour la ferme de démo d'Aiffel. Les schémas sont figés
dans ``fourmy_tools.json`` (cache de prompt), sans le paramètre ``ferme`` ; on les régénère avec
``python -m aiffel_demo.sync_tools`` contre une démo Fourmy chargée.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from aiffel.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec

SOURCE = "Fourmy (démo GAEC JOULIN)"
LICENCE = "Jeu de démonstration ekylibre/demo-data, CC-BY-SA-4.0"
SCHEMAS: dict[str, dict[str, Any]] = json.loads(
    (Path(__file__).with_name("fourmy_tools.json")).read_text(encoding="utf-8")
)


class FourmyError(Exception):
    pass


class FourmyMcp:
    """Appels d'outils au MCP de Fourmy (``POST /mcp``, sans état), clé d'API en en-tête."""

    def __init__(self, base_url: str, api_key: str, *, max_concurrency: int = 4) -> None:
        self.url = base_url.rstrip("/") + "/mcp"
        self._headers = {"x-api-key": api_key}
        self._semaphore = asyncio.Semaphore(max_concurrency)

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        async with self._semaphore:
            try:
                async with (
                    create_mcp_http_client(headers=self._headers) as http,
                    streamable_http_client(self.url, http_client=http) as (read, write),
                    ClientSession(read, write) as session,
                ):
                    await session.initialize()
                    result = await session.call_tool(name, arguments)
            except Exception as exc:
                raise FourmyError(f"Fourmy injoignable ({type(exc).__name__})") from None
        texts = [c.text for c in getattr(result, "content", []) if getattr(c, "type", "") == "text"]
        if getattr(result, "is_error", False) or getattr(result, "isError", False):
            # Message de Fourmy destiné à l'assistant (ferme, module, paramètre…).
            raise FourmyError("\n".join(texts)[:500] or "Fourmy a refusé la requête.")
        structured = getattr(result, "structured_content", None) or getattr(
            result, "structuredContent", None
        )
        if structured is not None:
            return structured
        return "\n".join(texts)


FourmyCaller = Callable[[str, dict[str, Any]], Awaitable[Any]]
DemoFarm = Callable[[], Awaitable[uuid.UUID | None]]


def _handler(remote: str, call: FourmyCaller, demo_farm: DemoFarm) -> Any:
    async def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
        if ctx.farm_id != await demo_farm():
            raise ToolFailure("Fourmy n'est raccordé qu'à la ferme de démonstration.")
        try:
            data = await call(remote, args)
        except FourmyError as exc:
            raise ToolFailure(f"Fourmy : {exc}") from None
        return ToolOutput(data, SOURCE, licence=LICENCE)

    return handler


def fourmy_tools(call: FourmyCaller, demo_farm: DemoFarm) -> list[ToolSpec]:
    """Outils ``fourmy_<nom>`` ; ``proposer_intervention`` dépose une proposition que le
    responsable de la ferme valide dans Fourmy (rien n'est écrit dans la ferme sans lui)."""
    return [
        ToolSpec(
            name=f"fourmy_{name}",
            description=spec["description"],
            input_schema=spec["input_schema"],
            handler=_handler(name, call, demo_farm),
            access="read" if spec["read_only"] else "propose",
            deposit=None if spec["read_only"] else ("fourmy", name),
        )
        for name, spec in sorted(SCHEMAS.items())
    ]
