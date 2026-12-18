"""Code source de la version qui tourne (AGPL-3.0, article 13).

Toute personne qui utilise Aiffel à distance (Telegram, pages web) doit pouvoir obtenir le code
source de la version qui tourne. Une version modifiée hébergée règle ``AIFFEL_SOURCE_URL`` sur son
propre dépôt ; ``AIFFEL_COMMIT`` désigne le commit déployé.
"""

import re

LICENSE = "AGPL-3.0-only"
DEFAULT_SOURCE_URL = "https://github.com/ekylibre/aiffel"

_FORGE = re.compile(r"^https://(github\.com|gitlab\.com|codeberg\.org)/[^/]+/[^/]+$")
_COMMIT = re.compile(r"^[0-9a-fA-F]{7,40}$")


def source_url(base: str = "", commit: str = "") -> str:
    """Adresse du code source ; sur une forge connue, celle du commit déployé s'il est connu."""
    url = (base.strip() or DEFAULT_SOURCE_URL).rstrip("/")
    sha = commit.strip()[:12]
    if sha and _COMMIT.match(sha) and _FORGE.match(url):
        return f"{url}/tree/{sha}"
    return url


def source_text(url: str) -> str:
    """Réponse de la commande ``/source``."""
    return (
        f"Aiffel est un logiciel libre, publié sous licence {LICENSE}. "
        f"Le code source de la version qui vous répond est ici :\n{url}"
    )
