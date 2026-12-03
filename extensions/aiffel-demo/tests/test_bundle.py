"""Lecture et téléchargement de la partie aiffel/ du jeu de démonstration."""

from pathlib import Path

import httpx
import pytest

from aiffel_demo.bundle import BundleError, fetch_bundle, read_bundle
from bundles import FARM_ID, tarball, write_bundle


def test_reads_a_verified_bundle(tmp_path: Path) -> None:
    bundle = read_bundle(write_bundle(tmp_path))
    assert bundle.version == "2026.12.0" and bundle.farm["farm"]["uuid"] == FARM_ID


def test_refuses_a_tampered_file(tmp_path: Path) -> None:
    write_bundle(tmp_path)
    (tmp_path / "aiffel" / "farm.yml").write_text("format: aiffel-demo/1\nfarm: {}\n")
    with pytest.raises(BundleError, match="empreinte"):
        read_bundle(tmp_path)


async def test_fetches_a_tag_once_and_keeps_only_aiffel(tmp_path: Path) -> None:
    source = write_bundle(tmp_path / "src")
    (source / "fourmy").mkdir()
    (source / "fourmy" / "big.json").write_text("{}")
    archive = tarball(source, "demo-data-2026.12.0", {"demo-data-2026.12.0/../../evil.txt": b"x"})
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"tag_name": "2026.12.0"})
        return httpx.Response(200, content=archive)

    cache = tmp_path / "cache"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        first = await fetch_bundle(http, "ekylibre/demo-data", "latest", cache)
        again = await fetch_bundle(http, "ekylibre/demo-data", "2026.12.0", cache)
    assert first.ref == again.ref == "2026.12.0" and first.farm == again.farm
    assert requests == [
        "https://api.github.com/repos/ekylibre/demo-data/releases/latest",
        "https://codeload.github.com/ekylibre/demo-data/tar.gz/refs/tags/2026.12.0",
    ]
    kept = sorted(str(p.relative_to(cache)) for p in cache.rglob("*") if p.is_file())
    assert kept == ["2026.12.0/aiffel/farm.yml", "2026.12.0/demo-data.yml"]
    assert not (tmp_path / "evil.txt").exists()
