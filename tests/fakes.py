"""Faux serveur Lyvre (API d'agent v1) pour les tests, branché sur ``httpx.MockTransport``."""

import json
from dataclasses import dataclass, field
from typing import Any, ClassVar

import httpx

LYVRE_KEY = "lyv_test_0123456789abcdefghij"  # clé factice


def _multipart_file(request: httpx.Request) -> tuple[str, str, bytes]:
    """Nom, type et octets du champ ``file`` d'un corps multipart (une seule pièce)."""
    from email.parser import BytesParser
    from email.policy import HTTP

    head = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    message = BytesParser(policy=HTTP).parsebytes(head + request.content)
    for part in message.iter_parts():
        if part.get_param("name", header="content-disposition") == "file":
            payload = part.get_payload(decode=True)
            return (
                str(part.get_filename() or ""),
                part.get_content_type(),
                payload if isinstance(payload, bytes) else b"",
            )
    raise ValueError("champ file absent")


@dataclass
class FakeLyvre:
    """Installation Lyvre : outils d'agent par REST, clé unique, domaines de la clé réglables.

    ``revoked`` simule une clé révoquée (401), ``rate_limited`` un dépassement de débit (429).
    ``requests`` garde (méthode, chemin, corps) de chaque appel ; les en-têtes gardés à part.
    """

    host: str = "app.lyvre.org"
    key: str = LYVRE_KEY
    reads: set[str] = field(default_factory=lambda: {"accounting", "purchases", "bank"})
    writes: set[str] = field(default_factory=set)
    revoked: bool = False
    rate_limited: bool = False
    requests: list[tuple[str, str, Any]] = field(default_factory=list)
    authorizations: list[str] = field(default_factory=list)
    # Pièces déposées (POST /api/v1/agent/files) : jeton → (nom, type, octets).
    files: dict[str, tuple[str, str, bytes]] = field(default_factory=dict)
    # Brouillons créés, par clé d'idempotence ou référence externe (un nouvel essai les renvoie).
    drafts: dict[str, dict[str, Any]] = field(default_factory=dict)

    WRITE_TOOLS: ClassVar[dict[str, str]] = {
        "create_purchase_draft": "purchases",
        "attach_document": "purchases",
        "create_supplier": "parties",
        "create_entry_draft": "accounting",
    }

    def _tools(self) -> list[dict[str, Any]]:
        from aiffel.connectors.lyvre.client import TOOL_SCHEMAS

        items = [
            {"name": name, "domain": spec["domain"], "access": "read"}
            for name, spec in TOOL_SCHEMAS.items()
            if spec["domain"] == "*" or spec["domain"] in self.reads
        ]
        items += [
            {"name": name, "domain": domain, "access": "write"}
            for name, domain in self.WRITE_TOOLS.items()
            if domain in self.writes
        ]
        return items

    def _result(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "get_context":
            return {
                "structure": {"name": "GAEC des Essais", "legal_form": "GAEC"},
                "fiscal_years": [{"label": "2026", "start": "2026-01-01", "end": "2026-12-31"}],
                "today": "2026-11-27",
            }
        if name == "list_purchases":
            return {
                "items": [
                    {
                        "id": 12,
                        "supplier": args.get("supplier") or "Coop du Pays",
                        "date": "2026-03-04",
                        "total_ttc": "1 200,00",
                        "url": f"https://{self.host}/purchases/12",
                    }
                ],
                "total": 1,
            }
        if name == "get_balances":
            return {"accounts": [{"number": "60111", "label": "Engrais", "balance": "8 450,00"}]}
        if name in self.WRITE_TOOLS:
            return self._draft(name, args)
        return {"ok": True, "tool": name}

    def _draft(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Comme Lyvre : brouillon « à vérifier », même objet pour une clé ou une référence vue."""
        if (token := args.get("file_token")) and token not in self.files:
            return {"error": "Pièce en attente introuvable."}
        for ref in (args.get("idempotency_key"), args.get("external_ref")):
            if ref and ref in self.drafts:
                return {**self.drafts[ref], "created": False}
        kind = {"create_supplier": "entity", "create_entry_draft": "entry"}.get(name, "purchase")
        number = len(self.drafts) + 40
        result: dict[str, Any] = {
            "created": True,
            "object": {"type": kind, "id": number},
            "url": f"https://{self.host}/{kind}s/{number}",
        }
        if name == "create_purchase_draft":
            supplier = args.get("supplier") or {}
            result |= {
                "purchase_id": number,
                "supplier": {"id": 7, "name": supplier.get("name") or "Coop de Saintonge"},
                "issue_date": args.get("issue_date"),
                "total": args.get("total") or "1 254,00",
                "has_attachment": bool(args.get("file_token")),
                "state": "à vérifier dans Lyvre",
            }
        elif name == "create_supplier":
            result |= {"party_id": number, "name": args.get("name"), "state": "à vérifier"}
        elif name == "attach_document":
            return {"created": False, "purchase_id": args.get("purchase_id"), "attached": True}
        for ref in (args.get("idempotency_key"), args.get("external_ref")):
            if ref:
                self.drafts[ref] = result
        return result

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != self.host:
            raise httpx.ConnectError("hôte inconnu", request=request)
        is_json = request.headers.get("content-type", "").startswith("application/json")
        body = json.loads(request.content) if request.content and is_json else None
        self.requests.append((request.method, request.url.path, body))
        self.authorizations.append(request.headers.get("Authorization", ""))
        if request.headers.get("Authorization") != f"Bearer {self.key}" or self.revoked:
            return httpx.Response(
                401,
                json={"error": {"code": "invalid_api_key", "message": "Clé d'API invalide."}},
            )
        if self.rate_limited:
            return httpx.Response(
                429,
                headers={"Retry-After": "12"},
                json={"error": {"code": "rate_limited", "message": "Trop de requêtes."}},
            )
        path = request.url.path
        if request.method == "POST" and path == "/api/v1/agent/files":
            if not self.writes:
                return httpx.Response(
                    403,
                    json={"error": {"code": "domain_forbidden", "message": "Aucun domaine écrit."}},
                )
            name, mime, data = _multipart_file(request)
            token = f"tok_{len(self.files) + 1}"
            self.files[token] = (name, mime, data)
            return httpx.Response(
                201, json={"file_token": token, "name": name, "mime": mime, "size": len(data)}
            )
        if request.method == "GET" and path == "/api/v1/agent/tools":
            return httpx.Response(200, json={"items": self._tools()})
        prefix = "/api/v1/agent/tools/"
        if request.method == "POST" and path.startswith(prefix):
            name = path.removeprefix(prefix)
            allowed = {t["name"] for t in self._tools()}
            if name not in allowed:
                return httpx.Response(
                    403,
                    json={
                        "error": {
                            "code": "domain_forbidden",
                            "message": "La clé « Aiffel » ne lit pas ce domaine.",
                        }
                    },
                )
            result = self._result(name, body or {})
            if "error" in result:
                return httpx.Response(
                    422, json={"error": {"code": "tool_error", "message": result["error"]}}
                )
            return httpx.Response(200, json={"result": result})
        return httpx.Response(404, json={"error": {"code": "not_found", "message": "Inconnu."}})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
