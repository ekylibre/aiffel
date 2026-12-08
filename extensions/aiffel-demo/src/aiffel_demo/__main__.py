"""Commandes de la démo.

    uv run python -m aiffel_demo load                    # dernière version publiée de demo-data
    uv run python -m aiffel_demo load --ref 2026.12.0    # une étiquette
    uv run python -m aiffel_demo load --path ../demo-data   # un clone local
    uv run python -m aiffel_demo export --day 2026-12-02     # export S3 d'un jour (refait avec --force)
    uv run python -m aiffel_demo to-eval --day 2026-12-02 > candidats.yaml
    uv run python -m aiffel_demo to-eval --file 02.jsonl.gz  # depuis un export téléchargé
    uv run python -m aiffel_demo golden --out duke.md        # 21 questions types (vrais tours)

Base et clé maître : celles de l'application (AIFFEL_DATABASE_URL, AIFFEL_MASTER_KEY) ; clés de
Fourmy et de Lyvre : FOURMY_DEMO_API_KEY, LYVRE_DEMO_SERVICE_KEY ; stockage : AIFFEL_S3_*.

``to-eval`` écrit des candidats au format du corpus de ``tests/eval`` (``text``, ``intent``,
``entities``) : l'intention est devinée (proposition d'intervention ou question), les entités
sont à annoter à la main, et rien n'entre dans le banc sans relecture (``review: true``).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import yaml  # type: ignore[import-untyped]

from aiffel.db.session import global_session, make_engine, make_sessionmaker
from aiffel.settings import Settings
from aiffel.vault import Keyring
from aiffel_demo.export import day_turns, decode
from aiffel_demo.extension import exporter, sources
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
            keyring = Keyring.parse(core.master_key.get_secret_value())
            fourmy, lyvre = sources(demo, http, core, sessions, keyring)
            service = DemoService(
                demo,
                sessions,
                keyring,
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


def _engine_and_settings() -> tuple[Any, DemoSettings] | None:
    core = Settings()
    if core.database_url is None:
        print("AIFFEL_DATABASE_URL est nécessaire.", file=sys.stderr)
        return None
    return make_engine(core.database_url.get_secret_value()), DemoSettings()


async def _export(day: date, force: bool) -> int:
    setup = _engine_and_settings()
    if setup is None:
        return 2
    engine, demo = setup
    try:
        async with httpx.AsyncClient(follow_redirects=False) as http:
            export = exporter(demo, make_sessionmaker(engine), http)
            if export is None:
                print("Stockage S3 non configuré (AIFFEL_S3_*).", file=sys.stderr)
                return 2
            result = await export.export_day(day, force=force)
    finally:
        await engine.dispose()
    state = "déjà exporté" if result.skipped else "exporté"
    print(f"{result.day} {state} : {result.turns} tour(s), {result.key}, sha256 {result.sha256}")
    return 0


def candidates(turns: list[dict[str, Any]], source: str) -> list[dict[str, Any]]:
    out = []
    for turn in turns:
        if turn.get("outcome") not in ("ok", "refused"):
            continue
        tools = [c["tool"] for c in turn.get("calls", [])]
        out.append(
            {
                "text": turn["question"],
                "intent": (
                    "record_intervention" if "fourmy_proposer_intervention" in tools else "qa_demo"
                ),
                "entities": [],
                "review": True,
                "source": source,
                "tools": tools,
                "answer": turn["answer"],
            }
        )
    return out


async def _to_eval(day: date | None, file: Path | None) -> int:
    if file is not None:
        turns, source = decode(file.read_bytes()), f"demo {file.name}"
    else:
        assert day is not None  # noqa: S101 (argparse : l'un ou l'autre)
        setup = _engine_and_settings()
        if setup is None:
            return 2
        engine, _ = setup
        try:
            async with global_session(make_sessionmaker(engine)) as session:
                turns = await day_turns(session, day)
        finally:
            await engine.dispose()
        source = f"demo {day}"
    yaml.safe_dump(candidates(turns, source), sys.stdout, allow_unicode=True, sort_keys=False)
    return 0


async def _golden(out: Path, only: list[str] | None) -> int:
    from aiffel.app.container import build_services  # assemblage complet (clés, Fourmy, Lyvre)
    from aiffel_demo import golden

    cases = [c for c in golden.load_cases() if not only or c.id in only]
    services = build_services()
    try:
        outcomes = await golden.run(services.dispatcher().handle, services.sessions, cases)
    finally:
        await services.aclose()
    out.write_text(golden.report(outcomes, DemoSettings().aiffel_demo_model), encoding="utf-8")
    passed = sum(o.passed for o in outcomes)
    print(f"{passed}/{len(outcomes)} questions avec les bons outils ; rapport : {out}")
    return 0 if passed == len(outcomes) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m aiffel_demo")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load", help="charge ou recharge la ferme de démo")
    group = load.add_mutually_exclusive_group()
    group.add_argument("--ref", default="latest")
    group.add_argument("--path", type=Path)
    export = commands.add_parser("export", help="exporte le journal d'un jour vers S3")
    export.add_argument("--day", type=date.fromisoformat, required=True)
    export.add_argument("--force", action="store_true")
    to_eval = commands.add_parser("to-eval", help="candidats pour le banc tests/eval")
    source = to_eval.add_mutually_exclusive_group(required=True)
    source.add_argument("--day", type=date.fromisoformat)
    source.add_argument("--file", type=Path)
    ask = commands.add_parser("golden", help="pose les questions types à Duke (tours payés)")
    ask.add_argument("--out", type=Path, default=Path("duke-golden.md"))
    ask.add_argument("--only", nargs="*", help="identifiants de questions")
    args = parser.parse_args(argv)
    if args.command == "golden":
        return asyncio.run(_golden(args.out, args.only))
    if args.command == "export":
        return asyncio.run(_export(args.day, args.force))
    if args.command == "to-eval":
        return asyncio.run(_to_eval(args.day, args.file))
    return asyncio.run(_load(args.ref, args.path))


if __name__ == "__main__":
    sys.exit(main())
