"""Indicateur de l'ADR-10 (lot F6) : plus aucune ligne d'Ekylibre dans le cœur.

Seules restent permises dans ``aiffel/`` et ``runtime/`` les mentions de l'éditeur et de ses
services : « Ekylibre SAS », les domaines (``ekylibre.com``, ``ekylibre.farm``…), l'image et le
dépôt publics, et ``ekylibre-billing``. Ce test n'est pas dans la liste des tests bloquants
(CLAUDE.md, règle 6) : il signale les mentions restantes, à retirer ou à justifier.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEGITIMATE = re.compile(
    r"ekylibre sas"
    r"|[\w.-]*ekylibre\.(com|farm|org)"
    r"|(ghcr\.io|github\.com)/ekylibre"
    r"|ekylibre[-_]billing",
    re.IGNORECASE,
)


def _mentions() -> list[str]:
    found = []
    for folder in ("aiffel", "runtime"):
        for path in sorted((ROOT / folder).rglob("*")):
            if not path.is_file() or path.suffix not in {".py", ".md", ".html", ".json", ".sql"}:
                continue
            for number, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                if "ekylibre" in LEGITIMATE.sub("", line).lower():
                    found.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()[:100]}")
    return found


def test_no_ekylibre_code_or_wording_left_in_the_core() -> None:
    assert _mentions() == []
    assert not list((ROOT / "aiffel" / "connectors" / "ekylibre").rglob("*.py"))


def test_legitimate_mentions_are_allowed() -> None:
    for line in (
        "Ekylibre SAS",
        "https://ekylibre.com",
        "id.ekylibre.farm",
        "ghcr.io/ekylibre/aiffel:main",
        "ekylibre-billing-client",
    ):
        assert "ekylibre" not in LEGITIMATE.sub("", line).lower(), line
    assert "ekylibre" in LEGITIMATE.sub("", "outil ekylibre_parcelles").lower()
