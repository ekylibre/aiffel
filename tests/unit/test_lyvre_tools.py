"""Outils Lyvre : lecture et brouillons de DEPOSITS seulement (bloquant), exploitant, domaines."""

import uuid
from datetime import date
from typing import Any

from aiffel.connectors.lyvre.client import (
    DRAFT_TOOLS,
    READ_TOOLS,
    TOOL_SCHEMAS,
    LyvreAuthError,
    LyvreError,
)
from aiffel.tools.catalog import phase1_tools
from aiffel.tools.deposits import deposit_tools
from aiffel.tools.lyvre import PREFIX, draft_summary, idempotency_key, lyvre_tools
from aiffel.tools.registry import ToolContext, ToolGateway

PHOTO = "joindre_photo"


def test_lyvre_tools_read_or_draft() -> None:
    """Bloquant (ADR-12) : les outils Lyvre sont exactement les lectures et les brouillons de
    DEPOSITS ; aucun ne comptabilise, ne valide ni ne supprime."""
    drafts = deposit_tools("lyvre") - {"upload_file"}
    assert drafts == DRAFT_TOOLS == {n for n, s in TOOL_SCHEMAS.items() if s.get("draft")}
    specs = {spec.name.removeprefix(PREFIX): spec for spec in lyvre_tools()}
    assert set(specs) == READ_TOOLS | drafts | {PHOTO}
    for name, spec in specs.items():
        assert spec.roles == {"owner"}, name
        if name in READ_TOOLS:
            assert spec.access == "read" and spec.requires == "lyvre" and spec.deposit is None
        else:
            assert spec.access == "propose" and spec.deposit in {
                ("lyvre", name),
                ("lyvre", "upload_file"),
            }
            assert spec.requires in ("lyvre_write", "lyvre_photo")
    forbidden = ("validate", "post_", "delete", "update", "send", "close", "lock")
    assert not [n for n in specs if any(word in n for word in forbidden)]
    # Le modèle ne fixe ni l'idempotence ni la référence, et n'envoie pas de fichier en ligne.
    for name in drafts:
        props = TOOL_SCHEMAS[name]["input_schema"].get("properties", {})
        assert not {"idempotency_key", "external_ref", "file"} & set(props), name
    catalog = {spec.name for spec in phase1_tools()}
    assert {f"{PREFIX}{n}" for n in specs} <= catalog


class StubLyvre:
    def __init__(
        self, error: Exception | None = None, result: dict[str, Any] | None = None
    ) -> None:
        self.error = error
        self.result = result or {"items": [], "url": "https://app.lyvre.org/purchases"}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.uploads: list[tuple[bytes, str, str]] = []

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, arguments))
        if self.error is not None:
            raise self.error
        return self.result

    async def upload_file(self, body: bytes, filename: str, mime: str) -> dict[str, Any]:
        self.uploads.append((body, filename, mime))
        return {"file_token": "tok_1", "name": filename, "mime": mime, "size": len(body)}


class Recorder:
    def __init__(self) -> None:
        self.records: list[tuple[Any, ...]] = []

    async def record(self, *args: Any, **kwargs: Any) -> None:
        self.records.append((*args, kwargs))


def _ctx(
    role: str,
    lyvre: StubLyvre | None,
    domains: set[str],
    writes: set[str] | None = None,
    photos: list[bytes] | None = None,
    deposits: Recorder | None = None,
) -> ToolContext:
    return ToolContext(
        farm_id=uuid.uuid4(),
        farm_name="Ferme",
        role=role,  # type: ignore[arg-type]
        user_id=uuid.uuid4(),
        today=date(2026, 11, 27),
        lyvre=lyvre,
        lyvre_domains=frozenset(domains),
        lyvre_write_domains=frozenset(writes or ()),
        photos=photos or [],
        deposits=deposits,  # type: ignore[arg-type]
    )


def _lyvre_names(gateway: ToolGateway, ctx: ToolContext) -> set[str]:
    return {s.name for s in gateway.available(ctx) if s.name.startswith(PREFIX)}


async def test_only_owners_see_lyvre_and_only_open_domains() -> None:
    gateway = ToolGateway(phase1_tools())
    owner = _ctx("owner", StubLyvre(), {"purchases"})
    visible = _lyvre_names(gateway, owner)
    assert "lyvre_list_purchases" in visible and "lyvre_get_context" in visible
    assert "lyvre_get_balances" not in visible and "lyvre_get_vat" not in visible
    assert _lyvre_names(gateway, _ctx("worker", StubLyvre(), {"purchases"})) == set()
    assert _lyvre_names(gateway, _ctx("owner", None, {"purchases"})) == set()

    refused = await gateway.execute(owner, "lyvre_get_balances", {"prefixes": "60"})
    assert refused.is_error and "indisponible" in refused.content
    worker = _ctx("worker", StubLyvre(), {"purchases"})
    assert (await gateway.execute(worker, "lyvre_list_purchases", {})).is_error


async def test_results_are_framed_with_their_source() -> None:
    stub = StubLyvre()
    ctx = _ctx("owner", stub, {"purchases"})
    result = await ToolGateway(phase1_tools()).execute(
        ctx, "lyvre_list_purchases", {"status": "unpaid"}
    )
    assert not result.is_error
    assert '"source": "Lyvre (Achats)"' in result.content
    assert stub.calls == [("list_purchases", {"status": "unpaid"})]


async def test_a_refused_key_stops_lyvre_for_the_turn() -> None:
    stub = StubLyvre(LyvreAuthError("clé refusée"))
    ctx = _ctx("owner", stub, {"purchases"})
    gateway = ToolGateway(phase1_tools())
    first = await gateway.execute(ctx, "lyvre_list_purchases", {})
    assert first.is_error and "connexion est à refaire" in first.content and ctx.lyvre_refused
    second = await gateway.execute(ctx, "lyvre_list_purchases", {})
    assert second.is_error and len(stub.calls) == 1


async def test_lyvre_messages_reach_the_model_as_tool_errors() -> None:
    ctx = _ctx("owner", StubLyvre(LyvreError("Exercice 2019 inconnu.")), {"accounting"})
    result = await ToolGateway(phase1_tools()).execute(
        ctx, "lyvre_get_balances", {"prefixes": "60"}
    )
    assert result.is_error and result.content == "Exercice 2019 inconnu."


async def test_drafts_need_a_domain_open_for_writing() -> None:
    gateway = ToolGateway(phase1_tools())
    reader = _lyvre_names(gateway, _ctx("owner", StubLyvre(), {"purchases"}))
    assert not {n for n in reader if "create" in n or "attach" in n or PHOTO in n}
    writer = _ctx("owner", StubLyvre(), {"purchases"}, writes={"purchases"})
    visible = _lyvre_names(gateway, writer)
    assert {"lyvre_create_purchase_draft", "lyvre_attach_document"} <= visible
    assert "lyvre_create_entry_draft" not in visible and f"{PREFIX}{PHOTO}" not in visible
    with_photo = _ctx("owner", StubLyvre(), set(), writes={"purchases"}, photos=[b"\xff\xd8x"])
    assert f"{PREFIX}{PHOTO}" in _lyvre_names(gateway, with_photo)
    worker = _ctx("worker", StubLyvre(), {"purchases"}, writes={"purchases"}, photos=[b"x"])
    assert _lyvre_names(gateway, worker) == set()


async def test_a_purchase_draft_is_deposited_with_code_fixed_references() -> None:
    result = {
        "created": True,
        "object": {"type": "purchase", "id": 41},
        "supplier": {"name": "Coop de Saintonge"},
        "total": "1 254,00",
        "issue_date": "2026-11-20",
        "url": "https://app.lyvre.org/purchases/41",
    }
    stub, recorder = StubLyvre(result=result), Recorder()
    ctx = _ctx("owner", stub, {"purchases"}, writes={"purchases"}, deposits=recorder)
    args = {"supplier": {"name": "Coop de Saintonge"}, "total": "1254", "file_token": "tok_1"}
    out = await ToolGateway(phase1_tools()).execute(ctx, "lyvre_create_purchase_draft", args)
    assert not out.is_error and "non comptabilisé" in out.content
    ((name, sent),) = stub.calls
    assert name == "create_purchase_draft" and sent["file_token"] == "tok_1"
    assert sent["idempotency_key"] == idempotency_key(ctx.turn_id, name, args)
    assert sent["external_ref"].startswith("aiffel:")
    (record,) = recorder.records
    assert record[2:6] == ("lyvre", "purchase", "purchase/41", draft_summary(name, result))
    assert record[-1]["status"] == "unknown"
    assert f"aiffel:{record[-1]['deposit_id']}" == sent["external_ref"]
    assert record[5] == "Facture d'achat — Coop de Saintonge — 1 254,00 € TTC — 2026-11-20"


async def test_a_retried_draft_is_not_recorded_twice() -> None:
    stub = StubLyvre(result={"created": False, "object": {"type": "purchase", "id": 41}})
    recorder = Recorder()
    ctx = _ctx("owner", stub, {"purchases"}, writes={"purchases"}, deposits=recorder)
    out = await ToolGateway(phase1_tools()).execute(
        ctx, "lyvre_create_purchase_draft", {"total": "10"}
    )
    assert not out.is_error and recorder.records == []


async def test_attach_document_sends_no_code_field() -> None:
    stub = StubLyvre(result={"attached": True})
    ctx = _ctx("owner", stub, {"purchases"}, writes={"purchases"}, deposits=Recorder())
    args = {"purchase_id": 41, "file_token": "tok_1"}
    await ToolGateway(phase1_tools()).execute(ctx, "lyvre_attach_document", args)
    assert stub.calls == [("attach_document", args)]


async def test_the_photo_goes_to_lyvre_without_reaching_the_model() -> None:
    photo = b"\xff\xd8\xff\xe0" + b"0" * 2000
    stub = StubLyvre()
    ctx = _ctx("owner", stub, set(), writes={"purchases"}, photos=[photo])
    out = await ToolGateway(phase1_tools()).execute(ctx, f"{PREFIX}{PHOTO}", {})
    assert not out.is_error and "tok_1" in out.content
    assert stub.uploads == [(photo, "photo.jpg", "image/jpeg")]
    assert "0000" not in out.content  # aucun octet de l'image dans le résultat
