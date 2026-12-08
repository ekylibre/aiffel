"""Aides communes aux évaluations sur un vrai modèle : trace des appels d'outils, coût d'un tour."""

from __future__ import annotations

from typing import Any

from aiffel.orchestrator.llm import Usage
from aiffel.tools.registry import ToolContext, ToolGateway, ToolResult

# Prix par million de jetons (entrée, sortie, lecture du cache, écriture du cache 5 min).
PRICES: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-sonnet-5-5": (2.0, 10.0, 0.20, 2.5),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
}


class RecordingGateway:
    """Passerelle réelle, avec la trace des appels (nom, arguments, erreur)."""

    def __init__(self, gateway: ToolGateway) -> None:
        self.gateway = gateway
        self.calls: list[tuple[str, dict[str, Any], bool]] = []

    def definitions(self, ctx: ToolContext) -> list[dict[str, Any]]:
        return self.gateway.definitions(ctx)

    async def execute(
        self, ctx: ToolContext, name: str, raw_input: dict[str, Any], seq: int = 0
    ) -> ToolResult:
        result = await self.gateway.execute(ctx, name, raw_input, seq)
        self.calls.append((name, raw_input, result.is_error))
        return result


def cost(model: str, usage: Usage) -> float:
    if usage.cost_usd:  # coût facturé, donné par le fournisseur (OpenRouter)
        return usage.cost_usd
    price_in, price_out, cache_read, cache_write = PRICES.get(model, (0.0, 0.0, 0.0, 0.0))
    return (
        usage.input_tokens * price_in
        + usage.output_tokens * price_out
        + usage.cache_read_tokens * cache_read
        + usage.cache_write_tokens * cache_write
    ) / 1_000_000
