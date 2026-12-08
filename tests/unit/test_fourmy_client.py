"""Client MCP de Fourmy (F1) : liste fermée, erreurs typées, clé jamais montrée, adresse sûre."""

import httpx2
import pytest

from aiffel.connectors.fourmy import client as fourmy_client
from aiffel.connectors.fourmy.client import (
    CALLABLE_TOOLS,
    READ_TOOLS,
    TOOL_SCHEMAS,
    FourmyAuthError,
    FourmyError,
    FourmyMcp,
    FourmyRateLimited,
    FourmySuspended,
    FourmyUnavailable,
    Resolver,
    parse_base_url,
)
from aiffel.vault import SecretValue
from tests.fake_fourmy import FOURMY_KEY, FOURMY_URL, FakeFourmy


def _client(fake: FakeFourmy, key: str = FOURMY_KEY) -> FourmyMcp:
    return FourmyMcp(FOURMY_URL, SecretValue(key), http_factory=fake.http)


def test_snapshot_has_no_farm_parameter_and_reads_are_flagged() -> None:
    assert "proposer_intervention" in TOOL_SCHEMAS and "proposer_intervention" not in READ_TOOLS
    assert {"plantations", "receptions", "chai", "parcelles", "registre_phyto"} <= READ_TOOLS
    for name, spec in TOOL_SCHEMAS.items():
        assert "ferme" not in spec["input_schema"].get("properties", {}), name


async def test_writes_are_refused_before_the_network() -> None:
    def no_network(headers: dict[str, str]) -> httpx2.AsyncClient:
        raise AssertionError("aucun appel réseau attendu")

    client = FourmyMcp(FOURMY_URL, SecretValue(FOURMY_KEY), http_factory=no_network)
    assert "proposer_intervention" in CALLABLE_TOOLS  # dépôt de la liste fermée (ADR-12)
    for name in ("supprimer_parcelle", "creer_intervention", "valider_proposition"):
        with pytest.raises(FourmyError, match="non autorisé"):
            await client.call(name, {})


async def test_account_reads_the_farm_and_the_tools_open_to_the_key() -> None:
    fake = FakeFourmy(modules={"parcels"})
    async with fake.running():
        account = await _client(fake).account()
    assert (account.farm_id, account.farm_name) == ("f-0001", "GAEC des Essais")
    assert account.tools == {"parcelles", "fiche_parcelle", "assolement"}
    assert fake.api_keys and set(fake.api_keys) == {FOURMY_KEY}


@pytest.mark.parametrize(("farms", "message"), [(0, "aucune ferme"), (2, "plusieurs fermes")])
async def test_account_wants_exactly_one_farm(farms: int, message: str) -> None:
    fake = FakeFourmy(farms=farms)
    async with fake.running():
        with pytest.raises(FourmyError, match=message):
            await _client(fake).account()


async def test_call_returns_structured_data_and_business_errors_reach_the_model() -> None:
    fake = FakeFourmy(modules={"parcels", "stocks"})
    async with fake.running():
        client = _client(fake)
        data = await client.call("parcelles", {"recherche": "petit"})
        assert data["parcelles"][0]["nom"] == "Petit champ"
        with pytest.raises(FourmyError, match="introuvable") as refused:
            await client.call("fiche_parcelle", {"parcelle": "Inconnue"})
        assert type(refused.value) is FourmyError


async def test_too_many_calls_is_retried_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fourmy_client, "RATE_LIMIT_WAIT", 0)
    fake = FakeFourmy(modules={"stocks"}, rate_limited=1)
    async with fake.running():
        client = _client(fake)
        stock = await client.call("stock", {})
        assert stock["articles"] and len(fake.calls) == 2
        fake.rate_limited = 2
        with pytest.raises(FourmyRateLimited, match="Trop d'appels"):
            await client.call("stock", {})
        assert len(fake.calls) == 4  # un seul nouvel essai


async def test_tool_no_longer_open_to_the_key_is_suspended() -> None:
    fake = FakeFourmy(modules={"parcels"})  # module Stocks fermé, ou ferme suspendue
    async with fake.running():
        with pytest.raises(FourmySuspended, match="Accès externes"):
            await _client(fake).call("stock", {})


async def test_list_tools_follows_the_open_modules() -> None:
    fake = FakeFourmy(modules={"stocks"}, can_propose=False)
    async with fake.running():
        assert await _client(fake).list_tools() == {"fermes", "stock"}


async def test_account_tells_whether_the_key_can_propose() -> None:
    for can_propose in (True, False):
        fake = FakeFourmy(can_propose=can_propose)
        async with fake.running():
            account = await _client(fake).account()
        assert account.can_propose is can_propose
        assert ("proposer_intervention" in account.tools) is can_propose


async def test_refused_key_is_an_auth_error_without_the_key() -> None:
    fake = FakeFourmy(revoked=True)
    async with fake.running():
        with pytest.raises(FourmyAuthError) as refused:
            await _client(fake).call("parcelles", {})
    assert FOURMY_KEY not in str(refused.value) and "/fourmy" in str(refused.value)


async def test_unreachable_fourmy_is_unavailable() -> None:
    def broken(headers: dict[str, str]) -> httpx2.AsyncClient:
        def fail(request: httpx2.Request) -> httpx2.Response:
            raise httpx2.ConnectError("refusé", request=request)

        return httpx2.AsyncClient(transport=httpx2.MockTransport(fail), headers=headers)

    client = FourmyMcp(FOURMY_URL, SecretValue(FOURMY_KEY), http_factory=broken)
    with pytest.raises(FourmyUnavailable) as down:
        await client.call("parcelles", {})
    assert FOURMY_KEY not in str(down.value)


def _dns(addresses: list[str]) -> Resolver:
    async def resolve(host: str) -> list[str]:
        return addresses

    return resolve


@pytest.mark.parametrize(
    ("raw", "allowed", "addresses", "expected"),
    [
        ("app.fourmy.org", ("fourmy.org",), [], "https://app.fourmy.org"),
        ("https://ferme.example.fr/", (), ["93.184.215.14"], "https://ferme.example.fr"),
        ("http://ferme.example.fr", (), ["93.184.215.14"], None),
        ("https://ferme.example.fr:8443", (), ["93.184.215.14"], None),
        ("https://intranet.example.fr", (), ["10.0.0.4"], None),
        ("https://local.example.fr", (), ["93.184.215.14", "127.0.0.1"], None),
        ("https://169.254.169.254", (), ["169.254.169.254"], None),
        ("https://fourmy.evil.example", ("fourmy.org",), [], None),
    ],
)
async def test_base_url_is_https_and_public(
    raw: str, allowed: tuple[str, ...], addresses: list[str], expected: str | None
) -> None:
    if expected is None:
        with pytest.raises(FourmyError, match="Adresse Fourmy"):
            await parse_base_url(raw, allowed, _dns(addresses))
    else:
        assert await parse_base_url(raw, allowed, _dns(addresses)) == expected
