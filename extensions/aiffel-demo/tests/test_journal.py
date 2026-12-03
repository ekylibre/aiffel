"""Tables de la démo, état et journal des échanges (vrai Postgres, rôle aiffel_app)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.session import global_session
from aiffel.extensions import ToolCallEvent, TurnEvent
from aiffel.testing import Database
from aiffel_demo import migrations
from aiffel_demo.budget import PRICES, Pricing
from aiffel_demo.journal import RESULT_MAX_BYTES, DemoState, Journal

Sessions = async_sessionmaker[AsyncSession]


def _turn(farm_id: uuid.UUID, turn_id: uuid.UUID, user_id: uuid.UUID) -> TurnEvent:
    return TurnEvent(
        farm_id=farm_id,
        turn_id=turn_id,
        user_id=user_id,
        channel="telegram",
        at=datetime.now(UTC),
        question="Mes parcelles ?",
        answer="Vingt parcelles.",
        model="anthropic:claude-haiku-5-5",
        outcome="ok",
        tokens_in=1200,
        tokens_out=80,
        latency_ms=900,
        tool_calls=1,
    )


def test_migrations_are_idempotent(database: Database) -> None:
    migrations.upgrade(database.owner_url)  # déjà appliquées par la fixture : rien à refaire


async def test_journal_records_demo_turns_only(app_sessions: Sessions) -> None:
    state = DemoState(app_sessions)
    demo, other, user = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with global_session(app_sessions) as session:
        await state.set(session, farm_id=str(demo), dataset_version="2026.12.0")
    journal = Journal(app_sessions, state, b"k" * 32, Pricing(PRICES, 0.95))

    turn = uuid.uuid4()
    await journal.on_tool_call(
        ToolCallEvent(
            demo, turn, 0, "fourmy_parcelles", {"recherche": "Petit"}, "x" * 70000, "ok", 120
        )
    )
    await journal.on_turn(_turn(demo, turn, user))
    await journal.on_turn(_turn(other, uuid.uuid4(), user))  # autre ferme : rien

    async with global_session(app_sessions) as session:
        turns = (
            await session.execute(
                text(
                    "SELECT id, visitor, outcome, dataset_version, cost_eur FROM aiffel.demo_turns "
                    "WHERE id = :id"
                ),
                {"id": turn},
            )
        ).all()
        calls = (
            await session.execute(
                text(
                    "SELECT tool, arguments, length(result) FROM aiffel.demo_tool_calls "
                    "WHERE turn_id = :id"
                ),
                {"id": turn},
            )
        ).all()
        others = await session.scalar(
            text("SELECT count(*) FROM aiffel.demo_turns WHERE visitor = :v AND id <> :id"),
            {"v": journal.visitor(user), "id": turn},
        )
    [(_, visitor, outcome, version, cost)] = turns
    # Haiku 5.5 : 1 200 jetons en entrée, 80 en sortie.
    assert float(cost) == round((1200 * 0.10 + 80 * 0.50) / 1_000_000 * 0.95, 6)
    assert visitor == journal.visitor(user) and str(user) not in visitor and len(visitor) == 16
    assert (outcome, version) == ("ok", "2026.12.0")
    [(tool, arguments, length)] = calls
    assert (tool, arguments) == ("fourmy_parcelles", {"recherche": "Petit"})
    assert RESULT_MAX_BYTES <= length < RESULT_MAX_BYTES + 20
    assert others == 0
