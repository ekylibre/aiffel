"""Régénère ``aiffel/connectors/lyvre/tool_schemas.json`` depuis un clone de Lyvre.

Sont gardés les outils de **lecture** et les outils d'écriture de **brouillons** listés dans
``DEPOSITS`` (``aiffel/tools/deposits.py``, ADR-12), marqués ``"draft": true``. Toute autre écriture
fait échouer la synchronisation : l'ajouter est une décision d'architecture. Dans les schémas des
brouillons, les champs fixés par le code (``idempotency_key``, ``external_ref``) et le contenu de
fichier en ligne (``file``) sont retirés : le modèle ne passe qu'un ``file_token``.

À lancer avec l'interpréteur d'un environnement où les dépendances de Lyvre sont installées :

    <venv-lyvre>/bin/python -I scripts/sync_lyvre_tools.py ../lyvre > /tmp/tools.json
    python scripts/sync_lyvre_tools.py --write /tmp/tools.json

La première forme interroge le registre ``app.services.agent_tools`` de Lyvre ; la seconde écrit
l'instantané trié (relire le diff : chaque nouvel outil devient un outil de l'agent).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "aiffel" / "connectors" / "lyvre" / "tool_schemas.json"
# Champs des brouillons que le modèle ne voit pas (fixés par le code, ou pièce en ligne).
HIDDEN = ("idempotency_key", "external_ref", "file")


def dump(lyvre_root: str) -> None:
    sys.path.insert(0, lyvre_root)
    from app.services import agent_tools  # type: ignore[import-not-found]

    tools = [
        {**t.definition(), "domain": t.domain, "access": t.access} for t in agent_tools.registry()
    ]
    print(json.dumps(tools, ensure_ascii=False))


def _model_schema(schema: dict[str, Any]) -> dict[str, Any]:
    props = {k: v for k, v in schema.get("properties", {}).items() if k not in HIDDEN}
    required = [k for k in schema.get("required", []) if k not in HIDDEN]
    return {**schema, "properties": props, **({"required": required} if required else {})}


def write(dump_file: str) -> None:
    sys.path.insert(0, str(ROOT))
    from aiffel.tools.deposits import deposit_tools

    drafts = deposit_tools("lyvre")
    tools = json.loads(Path(dump_file).read_text(encoding="utf-8"))
    unknown = [t["name"] for t in tools if t["access"] != "read" and t["name"] not in drafts]
    if unknown:
        raise SystemExit(f"Écritures Lyvre hors DEPOSITS (refusées) : {', '.join(unknown)}")
    snapshot: dict[str, dict[str, Any]] = {}
    for t in sorted(tools, key=lambda t: t["name"]):
        draft = t["access"] != "read"
        snapshot[t["name"]] = {
            "title": t["title"],
            "domain": t["domain"],
            "description": t["description"],
            "input_schema": _model_schema(t["inputSchema"]) if draft else t["inputSchema"],
            **({"draft": True} if draft else {}),
        }
    TARGET.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    count = sum("draft" in s for s in snapshot.values())
    print(f"{len(snapshot) - count} lectures et {count} brouillons écrits dans {TARGET}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--write":
        write(sys.argv[2])
    elif len(sys.argv) == 2:
        dump(sys.argv[1])
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(1)
