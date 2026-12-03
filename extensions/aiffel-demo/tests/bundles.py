"""Jeu de démonstration minimal pour les tests (manifeste et aiffel/farm.yml)."""

import hashlib
import io
import tarfile
from pathlib import Path

import yaml

FARM_ID = "29832a23-fa8f-587b-b515-88f7ec54e898"
FARM_YML = f"""format: aiffel-demo/1
farm: {{code: GAEC-JOULIN, name: GAEC JOULIN, uuid: {FARM_ID}, agent: {{name: Duke}}}}
connections: []
memory: []
welcome: Bonjour, je suis Duke.
"""


def write_bundle(root: Path, version: str = "2026.12.0") -> Path:
    (root / "aiffel").mkdir(parents=True, exist_ok=True)
    (root / "aiffel" / "farm.yml").write_text(FARM_YML, encoding="utf-8")
    sha = hashlib.sha256(FARM_YML.encode()).hexdigest()
    manifest = {
        "version": version,
        "contents": {
            "aiffel": {"path": "aiffel/", "format": "aiffel-demo/1", "sha256": {"farm.yml": sha}}
        },
    }
    (root / "demo-data.yml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    return root


def tarball(root: Path, prefix: str, extra: dict[str, bytes] | None = None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.add(path, arcname=f"{prefix}/{path.relative_to(root)}")
        for name, data in (extra or {}).items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()
