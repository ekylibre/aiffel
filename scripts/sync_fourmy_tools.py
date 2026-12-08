"""Régénère ``aiffel/connectors/fourmy/tool_schemas.json`` depuis le ``tools/list`` d'un Fourmy.

    FOURMY_URL=https://demo.fourmy.org FOURMY_API_KEY=fmy_… \\
        uv run python scripts/sync_fourmy_tools.py

La clé doit ouvrir **tous** les modules (et les propositions) d'une seule ferme : un outil absent de
la liste disparaîtrait de l'instantané. Le paramètre ``ferme`` est retiré (une clé = une ferme).
Relire le diff : chaque outil de lecture devient un outil de l'agent, et la description entre dans
la partie stable du prompt (cache).
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "aiffel" / "connectors" / "fourmy" / "tool_schemas.json"


def without_farm(schema: dict[str, Any]) -> dict[str, Any]:
    schema = json.loads(json.dumps(schema))
    schema.pop("$schema", None)
    schema.get("properties", {}).pop("ferme", None)
    required = [r for r in schema.get("required", []) if r != "ferme"]
    schema.pop("required", None)
    if required:
        schema["required"] = required
    return schema


async def main() -> None:
    url, key = os.environ.get("FOURMY_URL"), os.environ.get("FOURMY_API_KEY")
    if not url or not key:
        raise SystemExit("FOURMY_URL et FOURMY_API_KEY sont attendues")
    async with (
        create_mcp_http_client(headers={"x-api-key": key}) as http,
        streamable_http_client(url.rstrip("/") + "/mcp", http_client=http) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        listed = await session.list_tools()
    snapshot = {
        tool.name: {
            "description": tool.description or "",
            "input_schema": without_farm(tool.input_schema),
            "read_only": bool(tool.annotations and tool.annotations.read_only_hint),
        }
        for tool in listed.tools
    }
    TARGET.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    print(f"{len(snapshot)} outils écrits dans {TARGET}")


if __name__ == "__main__":
    asyncio.run(main())
