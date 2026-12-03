"""Partie ``aiffel/`` du jeu de démonstration (format ``aiffel-demo/1``) : lecture et vérification.

Source : un clone local de ekylibre/demo-data, ou l'archive d'une étiquette GitHub (``latest`` :
dernière version publiée), mise en cache par étiquette. Chaque fichier ``aiffel/`` est vérifié
contre les SHA-256 du manifeste ``demo-data.yml``.
"""

from __future__ import annotations

import hashlib
import io
import re
import shutil
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import yaml  # type: ignore[import-untyped]

FORMAT = "aiffel-demo/1"
TAG = re.compile(r"^[\w.-]{1,64}$")


class BundleError(Exception):
    pass


@dataclass(frozen=True)
class DemoBundle:
    ref: str
    version: str
    farm: dict[str, Any]  # contenu de aiffel/farm.yml


def read_bundle(root: Path, ref: str | None = None) -> DemoBundle:
    manifest_path = root / "demo-data.yml"
    if not manifest_path.is_file():
        raise BundleError(f"{manifest_path} absent")
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    part = (manifest.get("contents") or {}).get("aiffel") or {}
    if part.get("format") != FORMAT:
        raise BundleError(f"Format de la partie aiffel/ : {part.get('format')!r}, {FORMAT} attendu")
    hashes: dict[str, str] = part.get("sha256") or {}
    if "farm.yml" not in hashes:
        raise BundleError("aiffel/farm.yml absent du manifeste")
    for name, expected in hashes.items():
        path = root / part.get("path", "aiffel/") / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise BundleError(f"aiffel/{name} : empreinte différente du manifeste")
    farm = yaml.safe_load((root / part.get("path", "aiffel/") / "farm.yml").read_text("utf-8"))
    if farm.get("format") != FORMAT or not (farm.get("farm") or {}).get("uuid"):
        raise BundleError("aiffel/farm.yml illisible")
    return DemoBundle(ref=ref or str(root), version=str(manifest.get("version")), farm=farm)


async def resolve_ref(http: httpx.AsyncClient, repo: str, ref: str) -> str:
    if ref != "latest":
        return ref
    response = await http.get(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "aiffel-demo"},
        timeout=30.0,
    )
    if response.status_code != 200:
        raise BundleError(f"Dernière version de {repo} introuvable (HTTP {response.status_code})")
    return str(response.json()["tag_name"])


async def fetch_bundle(
    http: httpx.AsyncClient,
    repo: str,
    ref: str,
    cache: Path,
    base_url: str | None = None,
) -> DemoBundle:
    tag = await resolve_ref(http, repo, ref)
    if not TAG.match(tag):
        raise BundleError(f"Étiquette invalide : {tag!r}")
    target = cache / tag
    if not (target / "demo-data.yml").is_file():
        base = base_url or f"https://codeload.github.com/{repo}/tar.gz/refs/tags"
        response = await http.get(f"{base}/{tag}", timeout=300.0, follow_redirects=True)
        if response.status_code != 200:
            raise BundleError(f"Archive {repo}@{tag} : HTTP {response.status_code}")
        staging = cache / f".{tag}.tmp"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
            for member in archive.getmembers():
                # Premier dossier (« demo-data-<tag>/ ») retiré ; seuls le manifeste et aiffel/.
                parts = member.name.split("/", 1)
                if len(parts) != 2 or not (
                    parts[1] == "demo-data.yml" or parts[1].startswith("aiffel/")
                ):
                    continue
                member.name = parts[1]
                archive.extract(member, staging, filter="data")
        shutil.rmtree(target, ignore_errors=True)
        staging.rename(target)
    return read_bundle(target, tag)
