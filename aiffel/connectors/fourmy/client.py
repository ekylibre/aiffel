"""Client MCP de Fourmy (gestion agricole), avec une clé ``fmy_…`` par ferme (T2, ADR-13).

Fourmy expose ses outils sur ``POST <adresse>/mcp`` (Streamable HTTP, sans état). Une clé d'API
n'ouvre qu'une ferme : le paramètre ``ferme`` des outils n'est donc jamais envoyé. Règles :

- **Liste fermée** : seuls les outils de lecture de l'instantané ``tool_schemas.json`` et les
  dépôts autorisés (:data:`DEPOSIT_TOOLS`, ADR-12) peuvent être appelés ; tout autre nom est refusé
  ici, avant le réseau.
- La clé ne circule que dans l'en-tête ``x-api-key`` : jamais dans un journal, une URL ou un
  message d'erreur.
- Erreurs (conception T2 §4.2, adaptée à ce que fait le MCP de Fourmy) : les refus de l'API
  (403 module non ouvert, 404, 422, 429) arrivent en **résultat d'outil en erreur** dont le texte
  est destiné à l'assistant → :class:`FourmyError`. « Trop d'appels » (429) : un seul nouvel essai
  après :data:`RATE_LIMIT_WAIT` s, puis :class:`FourmyRateLimited`. Une ferme suspendue (ou un
  accès retiré) disparaît de la liste de la clé : ses outils deviennent inconnus →
  :class:`FourmySuspended`. Une clé refusée donne un HTTP 401 sur toute la requête →
  :class:`FourmyAuthError` ; le SDK MCP ne remonte pas le statut HTTP, un crochet de réponse le
  relève. Transport ou 5xx → :class:`FourmyUnavailable`.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

import httpx2
import structlog
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.shared.exceptions import MCPError

from aiffel.tools.deposits import deposit_tools
from aiffel.vault import SecretValue

log = structlog.get_logger()

TOOL_SCHEMAS: dict[str, dict[str, Any]] = json.loads(
    (Path(__file__).resolve().parent / "tool_schemas.json").read_text(encoding="utf-8")
)
READ_TOOLS: Final = frozenset(n for n, s in TOOL_SCHEMAS.items() if s.get("read_only"))
# Dépôts autorisés (propositions validées dans Fourmy, ADR-12) : liste fermée commune.
DEPOSIT_TOOLS: Final = deposit_tools("fourmy")
CALLABLE_TOOLS: Final = READ_TOOLS | DEPOSIT_TOOLS
KEY_PREFIX = "fmy_"
PROPOSE_TOOL = "proposer_intervention"
ERROR_MAX_CHARS = 500
# Attente avant l'unique nouvel essai après « Trop d'appels » (Fourmy n'envoie pas Retry-After).
RATE_LIMIT_WAIT = 2.0
_RATE_LIMITED = re.compile(r"(^|: )Trop d'appels", re.IGNORECASE)
# Outil absent de la liste de la clé : « Tool x not found » (SDK TypeScript, celui de Fourmy) ou
# « Unknown tool: x » (SDK Python), en résultat d'erreur ou en erreur JSON-RPC -32602.
_UNKNOWN_TOOL = re.compile(r"tool \S+ not found|unknown tool", re.IGNORECASE)
_INVALID_PARAMS = -32602

SUSPENDED = (
    "Fourmy n'ouvre plus cette information à Aiffel : ferme suspendue, ou module retiré de la clé "
    "(Ma ferme, puis Accès externes)."
)

# Fabrique du client HTTP du transport MCP (en-têtes déjà posés) ; remplacée dans les tests.
HttpFactory = Callable[[dict[str, str]], httpx2.AsyncClient]
Resolver = Callable[[str], Awaitable[list[str]]]


class FourmyError(Exception):
    """Refus ou panne ; le message peut être montré à l'utilisateur ou au modèle (aucun secret)."""


class FourmyAuthError(FourmyError):
    """Clé refusée (révoquée, expirée) : la connexion est à refaire."""


class FourmyUnavailable(FourmyError):
    """Fourmy injoignable ou réponse illisible."""


class FourmySuspended(FourmyError):
    """La clé n'ouvre plus la ferme ou ce module (ferme suspendue, accès retiré ou réduit)."""


class FourmyRateLimited(FourmyError):
    """Trop d'appels, même après un nouvel essai."""


@dataclass(frozen=True)
class FourmyAccount:
    """Ce que la clé ouvre, relevé au raccordement."""

    farm_id: str
    farm_name: str
    modules: tuple[str, ...]
    tools: frozenset[str]  # outils autorisés que Fourmy expose à cette clé (hors « fermes »)
    # La clé ouvre les propositions d'interventions (module en écriture), utiles à partir de F3.
    can_propose: bool = False


def default_http(headers: dict[str, str]) -> httpx2.AsyncClient:
    return create_mcp_http_client(headers=headers)


async def resolve_host(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast


async def parse_base_url(
    raw: str, allowed_domains: tuple[str, ...], resolve: Resolver = resolve_host
) -> str:
    """Adresse de l'installation Fourmy, en HTTPS (pas de SSRF).

    Avec une liste de domaines (mode hébergé, démo), l'hôte doit en faire partie. Sans liste (mode
    libre), tout hôte est accepté s'il ne désigne que des adresses publiques.
    """
    value = raw.strip().rstrip("/")
    if value and "://" not in value:
        value = f"https://{value}"
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    invalid = FourmyError(
        "Adresse Fourmy non reconnue : une adresse https est attendue "
        "(par exemple https://app.fourmy.org)."
    )
    if parts.scheme != "https" or not host or parts.port or parts.query or parts.username:
        raise invalid
    if allowed_domains:
        if not any(host == d or host.endswith(f".{d}") for d in allowed_domains):
            raise FourmyError(
                f"Adresse Fourmy non reconnue : une adresse sous {', '.join(allowed_domains)} "
                "est attendue."
            )
    else:
        try:
            addresses = await resolve(host)
        except OSError:
            raise FourmyError(f"Adresse Fourmy introuvable : {host}.") from None
        if not addresses or not all(_is_public(a) for a in addresses):
            raise invalid
    return f"https://{host}{parts.path.rstrip('/')}"


class FourmyMcp:
    """Appels d'outils au MCP de Fourmy, une session par appel (le serveur est sans état)."""

    def __init__(
        self,
        base_url: str,
        api_key: SecretValue,
        *,
        http_factory: HttpFactory = default_http,
        max_concurrency: int = 4,
    ) -> None:
        self.url = base_url.rstrip("/") + "/mcp"
        self._key = api_key
        self._http_factory = http_factory
        self._semaphore = asyncio.Semaphore(max_concurrency)

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        """Résultat d'un outil autorisé (données structurées si Fourmy en donne, sinon texte)."""
        if name not in CALLABLE_TOOLS:
            # Défense en profondeur : aucun autre chemin, même si la clé en a le droit (ADR-12).
            log.warning("fourmy.tool_refused", tool=name)
            raise FourmyError(f"Outil Fourmy « {name} » non autorisé dans Aiffel.")
        try:
            return await self._session(name, lambda s: self._call_tool(s, name, arguments))
        except FourmyRateLimited:
            if name in DEPOSIT_TOOLS:
                # Jamais de nouvel essai automatique d'un dépôt (risque R3 : proposition en double).
                raise
            await asyncio.sleep(RATE_LIMIT_WAIT)
            return await self._session(name, lambda s: self._call_tool(s, name, arguments))

    async def list_tools(self) -> frozenset[str]:
        """Outils que Fourmy expose à cette clé (selon les modules ouverts)."""

        async def run(session: ClientSession) -> frozenset[str]:
            return frozenset(t.name for t in (await session.list_tools()).tools)

        return await self._session("list_tools", run)

    async def account(self) -> FourmyAccount:
        """Vérifie la clé : la ferme qu'elle ouvre, ses modules et les outils exposés."""

        async def run(session: ClientSession) -> FourmyAccount:
            listed = {t.name for t in (await session.list_tools()).tools}
            farms = await self._call_tool(session, "fermes", {})
            items = farms.get("fermes") if isinstance(farms, dict) else None
            if not isinstance(items, list) or not items:
                raise FourmyError(
                    "Cette clé n'ouvre aucune ferme dans Fourmy (ferme suspendue ou accès retiré)."
                )
            if len(items) > 1:
                raise FourmyError(
                    "Cette clé ouvre plusieurs fermes : une clé par ferme est attendue."
                )
            farm = items[0]
            if not isinstance(farm, dict) or not farm.get("id"):
                raise FourmyUnavailable("Réponse inattendue de Fourmy.")
            modules = farm.get("modules") or []
            return FourmyAccount(
                farm_id=str(farm["id"])[:100],
                farm_name=str(farm.get("nom") or "Ferme")[:200],
                modules=tuple(str(m) for m in modules if isinstance(m, str)),
                tools=frozenset((listed & CALLABLE_TOOLS) - {"fermes"}),
                can_propose=PROPOSE_TOOL in listed,
            )

        return await self._session("fermes", run)

    @staticmethod
    async def _call_tool(session: ClientSession, name: str, arguments: dict[str, Any]) -> Any:
        result = await session.call_tool(name, arguments)
        texts = [c.text for c in getattr(result, "content", []) if getattr(c, "type", "") == "text"]
        if getattr(result, "is_error", False) or getattr(result, "isError", False):
            # Message de Fourmy destiné à l'assistant (module, paramètre, débit…).
            message = "\n".join(texts).strip()[:ERROR_MAX_CHARS]
            if _RATE_LIMITED.search(message):
                raise FourmyRateLimited(message)
            if _UNKNOWN_TOOL.search(message):
                raise FourmySuspended(SUSPENDED)
            raise FourmyError(message or "Fourmy a refusé la requête.")
        structured = getattr(result, "structured_content", None) or getattr(
            result, "structuredContent", None
        )
        if structured is not None:
            return structured
        return "\n".join(texts)

    async def _session[T](self, label: str, run: Callable[[ClientSession], Awaitable[T]]) -> T:
        statuses: list[int] = []

        async def record(response: httpx2.Response) -> None:
            statuses.append(response.status_code)

        started = time.monotonic()
        async with self._semaphore:
            try:
                http = self._http_factory({"x-api-key": self._key.reveal()})
                http.event_hooks["response"].append(record)
                async with (
                    http,
                    streamable_http_client(self.url, http_client=http) as (read, write),
                    ClientSession(read, write) as session,
                ):
                    await session.initialize()
                    value = await run(session)
            except Exception as exc:
                found = _fourmy_error(exc)
                if found is not None:
                    log.info("fourmy.call", tool=label, status="refused", ms=_ms(started))
                    raise found from None
                if 401 in statuses:
                    log.warning("fourmy.auth_refused", tool=label)
                    raise FourmyAuthError(
                        "La clé Fourmy est refusée (révoquée ou expirée). L'exploitant peut en "
                        "enregistrer une nouvelle avec /fourmy."
                    ) from None
                log.warning("fourmy.unreachable", tool=label, error=type(exc).__name__)
                raise FourmyUnavailable("Fourmy est injoignable pour le moment.") from None
        log.info("fourmy.call", tool=label, status="ok", ms=_ms(started))
        return value


def _fourmy_error(exc: BaseException) -> FourmyError | None:
    """:class:`FourmyError` levée dans la session, au besoin dans un groupe d'exceptions."""
    if isinstance(exc, FourmyError):
        return exc
    if isinstance(exc, MCPError) and (
        exc.args[:1] == (_INVALID_PARAMS,) and _UNKNOWN_TOOL.search(str(exc.args[1:2]))
    ):
        return FourmySuspended(SUSPENDED)
    for inner in getattr(exc, "exceptions", ()) or ():
        found = _fourmy_error(inner)
        if found is not None:
            return found
    return None


def _ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
