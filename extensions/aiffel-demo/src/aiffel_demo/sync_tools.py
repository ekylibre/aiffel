"""Régénère ``fourmy_tools.json`` depuis le ``tools/list`` d'une démo Fourmy chargée.

    DEMO_FOURMY_URL=http://127.0.0.1:3000 FOURMY_DEMO_API_KEY=fmy_… \\
        uv run python -m aiffel_demo.sync_tools

Le paramètre ``ferme`` est retiré (une seule ferme). Relire le diff : il change le prompt.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from aiffel_demo.settings import DemoSettings


def _without_farm(schema: dict[str, Any]) -> dict[str, Any]:
    schema = json.loads(json.dumps(schema))
    schema.pop("$schema", None)
    schema.get("properties", {}).pop("ferme", None)
    required = [r for r in schema.get("required", []) if r != "ferme"]
    schema.pop("required", None)
    if required:
        schema["required"] = required
    return schema


async def main() -> None:
    settings = DemoSettings()
    if settings.fourmy_demo_api_key is None:
        raise SystemExit("FOURMY_DEMO_API_KEY manquante")
    url = settings.demo_fourmy_url.rstrip("/") + "/mcp"
    headers = {"x-api-key": settings.fourmy_demo_api_key.get_secret_value()}
    async with (
        create_mcp_http_client(headers=headers) as http,
        streamable_http_client(url, http_client=http) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        listed = await session.list_tools()
    out = {
        tool.name: {
            "description": tool.description or "",
            "input_schema": _without_farm(tool.input_schema),
            "read_only": bool(tool.annotations and tool.annotations.read_only_hint),
        }
        for tool in listed.tools
    }
    path = Path(__file__).with_name("fourmy_tools.json")
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    print(f"{len(out)} outils écrits dans {path}")


if __name__ == "__main__":
    asyncio.run(main())
