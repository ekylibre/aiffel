"""Budget d'IA de la démo : coût d'un tour, cumul du jour, refus au-delà d'un euro."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from aiffel_demo.budget import EXHAUSTED, PRICES, DailyBudget, Pricing, paris_day, parse_prices
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.session import global_session
from aiffel.extensions import UsageEvent

Sessions = async_sessionmaker[AsyncSession]
OPUS = "anthropic:claude-opus-5-5"


def test_cost_counts_cache_reads_at_their_own_price() -> None:
    pricing = Pricing(PRICES, eur_per_usd=0.95)
    # 10 000 jetons neufs (4 $/M), 50 000 lus en cache (0,20 $/M), 1 000 en sortie (20 $/M).
    cost = pricing.cost_eur(OPUS, 61_000, 1_000, cache_read=50_000, cache_write=1_000)
    usd = (10_000 * 4 + 50_000 * 0.20 + 1_000 * 5 + 1_000 * 20) / 1_000_000
    assert cost == Decimal(str(round(usd * 0.95, 6)))
    # Modèle inconnu : prix du plus cher (Fable), jamais gratuit.
    assert pricing.cost_eur("x:inconnu", 1_000_000, 0, 0, 0) == Decimal("7.6")


def test_prices_can_be_overridden() -> None:
    table = parse_prices(
        '{"claude-opus-5-5": {"input": 1, "output": 2, "cache_read": 0, '
        '"cache_write": 0}, "mon-modele": {"input": 3, "output": 4, '
        '"cache_read": 0, "cache_write": 0}}'
    )
    assert table["claude-opus-5-5"].input == 1 and table["mon-modele"].output == 4
    assert table["claude-haiku-5-5"] == PRICES["claude-haiku-5-5"]


async def test_daily_budget_allows_then_refuses(app_sessions: Sessions) -> None:
    budget = DailyBudget(Pricing(PRICES, 0.95), Decimal("1.00"), "claude-opus-5-5")
    farm = uuid.uuid4()
    async with global_session(app_sessions) as session:
        await session.execute(text("DELETE FROM aiffel.demo_budget_days"))
        first = await budget.platform_credit(session, farm)
    assert first.allowed and first.token_budget == int(1.0 / (4 * 0.95 / 1_000_000))

    def usage(tokens_out: int, platform: bool = True, model: str = OPUS) -> UsageEvent:
        return UsageEvent(
            farm, datetime.now(UTC), model, tokens_in=0, tokens_out=tokens_out, platform=platform
        )

    async with global_session(app_sessions) as session:
        await budget.on_usage(session, usage(30_000))  # 0,60 $ → 0,57 €
        await budget.on_usage(session, usage(30_000, platform=False))  # clé de la ferme
        await budget.on_usage(session, usage(0, model="stt:small"))  # transcription locale
        middle = await budget.platform_credit(session, farm)
        assert await budget.spent(session) == Decimal("0.57")
    assert middle.allowed and middle.token_budget == int(0.43 / (4 * 0.95 / 1_000_000))

    async with global_session(app_sessions) as session:
        await budget.on_usage(session, usage(30_000))  # 1,14 € : budget dépassé
        refused = await budget.platform_credit(session, farm)
        day = await session.scalar(text("SELECT day FROM aiffel.demo_budget_days"))
    assert not refused.allowed and refused.message == EXHAUSTED
    assert day == paris_day()


async def test_the_core_resolver_applies_the_demo_budget(app_sessions: Sessions, keyring) -> None:  # type: ignore[no-untyped-def]
    import httpx
    import pytest
    from pydantic import SecretStr

    from aiffel.farm_llm import FarmLLMService, NoPlatformCredit
    from aiffel.settings import Settings
    from aiffel.testing import create_farm

    farm = await create_farm(app_sessions, keyring, "GAEC JOULIN")
    settings = Settings(
        llm_provider="anthropic",
        llm_model="claude-haiku-5-5",
        anthropic_api_key=SecretStr("sk-ant-essai"),
    )
    budget = DailyBudget(Pricing(PRICES, 0.95), Decimal("1.00"), settings.llm_model)
    async with httpx.AsyncClient() as http:
        llm = FarmLLMService(app_sessions, keyring, settings, http, credit_policy=budget)
        async with global_session(app_sessions) as session:
            await session.execute(text("DELETE FROM aiffel.demo_budget_days"))
        resolved = await llm.resolve(farm)
        assert resolved is not None and not resolved.own_key
        # Haiku 5.5 : 0,10 $/M en entrée → environ 10,5 millions de jetons pour 1 €.
        assert resolved.token_budget == int(1.0 / (0.10 * 0.95 / 1_000_000))
        async with global_session(app_sessions) as session:
            await session.execute(
                text("INSERT INTO aiffel.demo_budget_days (day, spent_eur) VALUES (:d, 1.01)"),
                {"d": paris_day()},
            )
        with pytest.raises(NoPlatformCredit) as refused:
            await llm.resolve(farm)
    assert refused.value.message == EXHAUSTED
