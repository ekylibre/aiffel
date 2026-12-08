"""Outils Lyvre de l'agent : lecture de la comptabilité et brouillons à vérifier (T4, F5).

Un outil ``lyvre_<nom>`` par outil de l'instantané ``connectors/lyvre/tool_schemas.json``,
proposé seulement aux exploitants (données comptables et de paie), si la ferme a une connexion
Lyvre active :

- **lecture** : si la clé lit le domaine de l'outil (Comptabilité, Banque, Achats…) ;
- **brouillons** (``draft`` dans l'instantané, listés dans ``DEPOSITS``, ADR-12) : si la clé écrit
  dans le domaine. Lyvre ne crée que des brouillons « à vérifier », jamais comptabilisés. Le code
  fixe ``idempotency_key`` et ``external_ref`` (``aiffel:<id du dépôt>``) : un nouvel essai ne crée
  pas de doublon. Chaque brouillon créé est gardé dans ``deposits`` (état ``unknown`` : Lyvre
  n'expose pas encore l'état d'un brouillon, R4) et inscrit au journal d'audit ;
- ``lyvre_joindre_photo`` dépose la photo du message (``ctx.photos``, en mémoire) et rend un
  ``file_token`` ; **le modèle ne voit jamais l'image**.

Test bloquant : ``tests/unit/test_lyvre_tools.py::test_lyvre_tools_read_or_draft`` (exactement
lecture et brouillons de ``DEPOSITS``).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any, Final

import structlog
from pydantic import BaseModel

from aiffel.connectors.lyvre.client import (
    DOMAIN_LABELS,
    DRAFT_TOOLS,
    READ_TOOLS,
    TOOL_SCHEMAS,
    UPLOAD,
    LyvreAuthError,
    LyvreError,
)
from aiffel.tools.registry import ToolContext, ToolFailure, ToolOutput, ToolSpec

log = structlog.get_logger()

PREFIX = "lyvre_"
OWNER: Final = frozenset({"owner"})
DRAFT_STATE = "brouillon à vérifier dans Lyvre, non comptabilisé"
SUMMARY_MAX_CHARS = 200
# Brouillons qui créent un objet suivi dans ``deposits`` (la pièce jointe complète un brouillon).
KIND_OF: Final = {
    "create_purchase_draft": "purchase",
    "create_entry_draft": "entry",
    "create_supplier": "supplier",
}
LYVRE_REFUSED = (
    "La clé Lyvre a été refusée : la connexion est à refaire. N'appelle plus Lyvre pendant ce "
    "tour ; réponds sans inventer de chiffres comptables."
)


def _source(domain: str) -> str:
    label = DOMAIN_LABELS.get(domain)
    return f"Lyvre ({label})" if label else "Lyvre"


def _handler(remote_name: str, domain: str) -> Any:
    async def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
        if ctx.lyvre is None or ctx.lyvre_refused:
            raise ToolFailure("Lyvre n'est pas disponible pour ce tour.")
        try:
            data = await ctx.lyvre.call(remote_name, args)
        except LyvreAuthError:
            ctx.lyvre_refused = True
            raise ToolFailure(LYVRE_REFUSED) from None
        except LyvreError as exc:
            raise ToolFailure(str(exc)) from None
        return ToolOutput(data, _source(domain))

    return handler


def idempotency_key(turn_id: uuid.UUID, name: str, args: dict[str, Any]) -> str:
    """Même tour, même outil, mêmes arguments : même clé (un nouvel essai ne double rien)."""
    canonical = json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(f"{turn_id}|{name}|{canonical}".encode()).hexdigest()


def draft_summary(name: str, result: dict[str, Any]) -> str:
    """Une ligne produite par le code à partir de la réponse de Lyvre."""
    if name == "create_purchase_draft":
        supplier = result.get("supplier") or {}
        parts = [
            "Facture d'achat",
            str(supplier.get("name") or "") if isinstance(supplier, dict) else "",
            f"{result['total']} € TTC" if result.get("total") else "",
            str(result.get("issue_date") or ""),
        ]
    elif name == "create_supplier":
        parts = ["Fournisseur à vérifier", str(result.get("name") or "")]
    else:
        parts = [
            "Écriture au brouillard",
            str(result.get("date") or result.get("entry_date") or ""),
        ]
    return " ".join(" — ".join(p for p in parts if p).split())[:SUMMARY_MAX_CHARS]


def _object_ref(result: dict[str, Any]) -> str | None:
    obj = result.get("object")
    if isinstance(obj, dict) and obj.get("type") and obj.get("id") is not None:
        return f"{obj['type']}/{obj['id']}"[:100]
    return None


def _draft_handler(remote_name: str, domain: str) -> Any:
    async def handler(ctx: ToolContext, args: dict[str, Any]) -> ToolOutput:
        if ctx.lyvre is None or ctx.lyvre_refused:
            raise ToolFailure("Lyvre n'est pas disponible pour ce tour.")
        deposit_id = uuid.uuid4()
        arguments = dict(args)
        if remote_name in KIND_OF:  # attach_document n'a pas ces champs (Lyvre refuse l'inconnu)
            arguments["idempotency_key"] = idempotency_key(ctx.turn_id, remote_name, args)
            arguments["external_ref"] = f"aiffel:{deposit_id}"
        try:
            data = await ctx.lyvre.call(remote_name, arguments)
        except LyvreAuthError:
            ctx.lyvre_refused = True
            raise ToolFailure(LYVRE_REFUSED) from None
        except LyvreError as exc:
            raise ToolFailure(str(exc)) from None
        reference = _object_ref(data)
        kind = KIND_OF.get(remote_name)
        if kind and reference and data.get("created") and ctx.deposits is not None:
            try:
                await ctx.deposits.record(
                    ctx.farm_id,
                    ctx.user_id,
                    "lyvre",
                    kind,
                    reference,
                    draft_summary(remote_name, data),
                    deposit_id=deposit_id,
                    status="unknown",
                )
            except Exception as exc:
                # Le brouillon existe dans Lyvre : ne pas faire échouer l'outil.
                log.error("deposit.record_failed", connector="lyvre", error=type(exc).__name__)
        return ToolOutput({**data, "etat": DRAFT_STATE}, f"{_source(domain)}, brouillon")

    return handler


class NoInput(BaseModel):
    pass


async def _attach_photo(ctx: ToolContext, _args: dict[str, Any]) -> ToolOutput:
    if ctx.lyvre is None or ctx.lyvre_refused:
        raise ToolFailure("Lyvre n'est pas disponible pour ce tour.")
    if not ctx.photos:
        raise ToolFailure("Aucune photo dans ce message.")
    body = ctx.photos[0]
    mime, name = (
        ("image/png", "photo.png") if body[:4] == b"\x89PNG" else ("image/jpeg", "photo.jpg")
    )
    try:
        data = await ctx.lyvre.upload_file(body, name, mime)
    except LyvreAuthError:
        ctx.lyvre_refused = True
        raise ToolFailure(LYVRE_REFUSED) from None
    except LyvreError as exc:
        raise ToolFailure(str(exc)) from None
    return ToolOutput(
        {
            "file_token": data["file_token"],
            "taille_octets": data.get("size"),
            "suite": "passe ce file_token à lyvre_create_purchase_draft (ou attach_document)",
        },
        "Lyvre (Documents)",
    )


def lyvre_tools() -> list[ToolSpec]:
    reads = [
        ToolSpec(
            name=f"{PREFIX}{name}",
            description=f"Lyvre (comptabilité) — {spec['title']} : {spec['description']}",
            input_schema=spec["input_schema"],
            handler=_handler(name, spec["domain"]),
            roles=OWNER,
            requires="lyvre",
            domain=spec["domain"],
        )
        for name, spec in sorted(TOOL_SCHEMAS.items())
        if name in READ_TOOLS
    ]
    drafts = [
        ToolSpec(
            name=f"{PREFIX}{name}",
            description=(f"Lyvre (brouillon à vérifier) — {spec['title']} : {spec['description']}"),
            input_schema=spec["input_schema"],
            handler=_draft_handler(name, spec["domain"]),
            roles=OWNER,
            access="propose",
            requires="lyvre_write",
            domain=spec["domain"],
            deposit=("lyvre", name),
        )
        for name, spec in sorted(TOOL_SCHEMAS.items())
        if name in DRAFT_TOOLS
    ]
    photo = ToolSpec(
        f"{PREFIX}joindre_photo",
        "Lyvre — dépose la photo jointe au message (facture, ticket) comme pièce et rend un "
        "file_token à passer à lyvre_create_purchase_draft. Sans argument : tu ne vois pas la "
        "photo.",
        _attach_photo,
        NoInput,
        roles=OWNER,
        access="propose",
        requires="lyvre_photo",
        domain="purchases",
        deposit=("lyvre", UPLOAD),
    )
    return [*reads, *drafts, photo]
