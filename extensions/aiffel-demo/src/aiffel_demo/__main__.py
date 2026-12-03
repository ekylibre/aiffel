"""Commandes de la démo.

    uv run python -m aiffel_demo load                    # dernière version publiée de demo-data
    uv run python -m aiffel_demo load --ref 2026.12.0    # une étiquette
    uv run python -m aiffel_demo load --path ../demo-data   # un clone local

Base et clé maître : celles de l'application (AIFFEL_DATABASE_URL, AIFFEL_MASTER_KEY) ; clés de
Fourmy et de Lyvre : FOURMY_DEMO_API_KEY, LYVRE_DEMO_SERVICE_KEY.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import httpx

from aiffel.db.session import make_engine, make_sessionmaker
from aiffel.settings import Settings
from aiffel.vault import Keyring
from aiffel_demo.extension import sources
from aiffel_demo.journal import DemoState
from aiffel_demo.service import DemoService
from aiffel_demo.settings import DemoSettings


async def _load(ref: str, path: Path | None) -> int:
    core, demo = Settings(), DemoSettings()
    if core.database_url is None or core.master_key is None:
        print("AIFFEL_DATABASE_URL et AIFFEL_MASTER_KEY sont nécessaires.", file=sys.stderr)
        return 2
    engine = make_engine(core.database_url.get_secret_value())
    async with httpx.AsyncClient(follow_redirects=False) as http:
        try:
            sessions = make_sessionmaker(engine)
            fourmy, lyvre = sources(demo, http)
            service = DemoService(
                demo,
                sessions,
                Keyring.parse(core.master_key.get_secret_value()),
                DemoState(sessions),
                http,
                fourmy,
                lyvre,
            )
            status = await service.start(ref, path)
        finally:
            await engine.dispose()
    if status.state != "done" or status.result is None:
        print(f"Échec du chargement de la démo ({status.ref}) : {status.error}", file=sys.stderr)
        return 1
    r = status.result
    created = "créée" if r["created"] else "remise à zéro"
    print(f"Démo {r['version']} ({status.ref}) chargée : ferme {r['farm']} {created}.")
    for source, check in (r["checks"] or {"sources": "non vérifiées"}).items():
        print(f"  {source} : {check}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m aiffel_demo")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load", help="charge ou recharge la ferme de démo")
    group = load.add_mutually_exclusive_group()
    group.add_argument("--ref", default="latest")
    group.add_argument("--path", type=Path)
    args = parser.parse_args(argv)
    return asyncio.run(_load(args.ref, args.path))


if __name__ == "__main__":
    sys.exit(main())
