"""Budget de la démo (lot W3.7, A5) : 1 € par jour sur la clé d'IA de la plateforme.

Le cœur ne connaît pas le coût d'un tour chez Anthropic (``cost_usd`` vaut 0) : l'extension le
calcule à partir des jetons (entrée, sortie, cache lu, cache écrit) et d'une table de prix par
modèle, convertie en euros. Chaque tour payé par la plateforme s'ajoute à ``demo_budget_days``
(jour de Paris). La règle de crédit refuse dès que le budget du jour est atteint (message fixe de
Duke) ; sinon elle donne au tour un plafond de jetons égal à ce qui reste, compté au prix de
l'entrée (l'agent s'arrête en cours de tour s'il l'atteint ; le dépassement reste borné à un tour).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aiffel.extensions import CreditDecision, UsageEvent

log = structlog.get_logger()

PARIS = ZoneInfo("Europe/Paris")
EXHAUSTED = (
    "🦉 Duke a dépensé tout son budget d'IA de la journée pour la démo. Revenez demain ! "
    "En attendant, le fil public montre les échanges du jour."
)


@dataclass(frozen=True)
class Price:
    """Dollars par million de jetons."""

    input: float
    output: float
    cache_read: float
    cache_write: float


# Tarifs de l'API Anthropic (novembre 2026) ; écriture du cache : 1,25 × l'entrée (5 minutes).
# Haiku 5.5 : prix des requêtes jusqu'à 100 000 jetons d'entrée.
PRICES: dict[str, Price] = {
    "claude-fable-5-2": Price(8.0, 40.0, 0.20, 10.0),
    "claude-opus-5-5": Price(4.0, 20.0, 0.20, 5.0),
    "claude-sonnet-5-5": Price(2.0, 10.0, 0.10, 2.5),
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
}
# Modèle inconnu : compté au prix du plus cher (prudence).
FALLBACK = max(PRICES.values(), key=lambda p: p.output)


def parse_prices(raw: str | None) -> dict[str, Price]:
    """Table par défaut, complétée ou remplacée par ``AIFFEL_DEMO_PRICES`` (JSON)."""
    table = dict(PRICES)
    for model, value in (json.loads(raw) if raw else {}).items():
        table[model] = Price(**value)
    return table


def model_name(label: str) -> str:
    """« anthropic:claude-haiku-5-5 » → « claude-haiku-5-5 »."""
    return label.split(":", 1)[-1]


class Pricing:
    def __init__(self, prices: dict[str, Price], eur_per_usd: float) -> None:
        self.prices = prices
        self.eur_per_usd = eur_per_usd

    def price(self, model: str) -> Price:
        price = self.prices.get(model_name(model))
        if price is None:
            log.warning("demo.price_unknown")
            return FALLBACK
        return price

    def cost_eur(
        self, model: str, tokens_in: int, tokens_out: int, cache_read: int, cache_write: int
    ) -> Decimal:
        price = self.price(model)
        fresh = max(tokens_in - cache_read - cache_write, 0)
        usd = (
            fresh * price.input
            + tokens_out * price.output
            + cache_read * price.cache_read
            + cache_write * price.cache_write
        ) / 1_000_000
        return Decimal(str(round(usd * self.eur_per_usd, 6)))

    def tokens_for(self, model: str, eur: Decimal) -> int:
        """Jetons que ``eur`` paie au prix de l'entrée (borne du tour)."""
        per_token_eur = self.price(model).input * self.eur_per_usd / 1_000_000
        return max(int(float(eur) / per_token_eur), 0)


def paris_day(at: datetime | None = None) -> date:
    return (at or datetime.now(UTC)).astimezone(PARIS).date()


class DailyBudget:
    """``CreditPolicy`` et crochet ``on_usage`` : un budget pour toute l'instance de démo."""

    def __init__(self, pricing: Pricing, daily_eur: Decimal, model: str) -> None:
        self.pricing = pricing
        self.daily_eur = daily_eur
        self.model = model  # modèle de la plateforme (les visiteurs ne le changent pas)

    async def spent(self, session: AsyncSession, day: date | None = None) -> Decimal:
        value = await session.scalar(
            text("SELECT spent_eur FROM aiffel.demo_budget_days WHERE day = :d"),
            {"d": day or paris_day()},
        )
        return Decimal(value or 0)

    async def platform_credit(self, session: AsyncSession, farm_id: object) -> CreditDecision:
        remaining = self.daily_eur - await self.spent(session)
        if remaining <= 0:
            return CreditDecision(False, EXHAUSTED)
        return CreditDecision(True, token_budget=self.pricing.tokens_for(self.model, remaining))

    async def on_usage(self, session: AsyncSession, event: UsageEvent) -> None:
        if not event.platform or event.model.startswith("stt:"):
            return  # clé de la ferme, ou transcription locale : rien à payer pour la démo
        cost = self.pricing.cost_eur(
            event.model,
            event.tokens_in,
            event.tokens_out,
            event.cache_read_tokens,
            event.cache_write_tokens,
        )
        await session.execute(
            text(
                "INSERT INTO aiffel.demo_budget_days (day, spent_eur) VALUES (:d, :c) "
                "ON CONFLICT (day) DO UPDATE SET spent_eur = demo_budget_days.spent_eur + :c"
            ),
            {"d": paris_day(event.at), "c": cost},
        )
