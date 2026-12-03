"""Tables de la démo (entry point ``aiffel.migrations``), lancées après les migrations du cœur.

Journal public de la démo (les échanges sont montrés sur le fil public, visiteurs pseudonymisés) :
ces tables ne sont pas propres à une ferme et n'ont pas de RLS. Le rôle ``aiffel_app`` y lit et
écrit. Chaque version s'applique une fois, dans l'ordre, sous verrou.
"""

from __future__ import annotations

from sqlalchemy import create_engine, text

TABLES = (
    "demo_schema_version",
    "demo_state",
    "demo_turns",
    "demo_tool_calls",
    "demo_budget_days",
    "demo_exports",
    "demo_visitors",
)

VERSIONS: list[list[str]] = [
    [
        """CREATE TABLE aiffel.demo_state (
            key text PRIMARY KEY,
            value text NOT NULL,
            updated_at timestamptz NOT NULL DEFAULT now())""",
        """CREATE TABLE aiffel.demo_turns (
            id uuid PRIMARY KEY,
            at timestamptz NOT NULL,
            channel text NOT NULL,
            visitor text NOT NULL,
            question text NOT NULL,
            answer text NOT NULL,
            model text NOT NULL,
            tokens_in integer NOT NULL DEFAULT 0,
            tokens_out integer NOT NULL DEFAULT 0,
            cost_eur numeric(12, 6) NOT NULL DEFAULT 0,
            latency_ms integer NOT NULL DEFAULT 0,
            tool_calls integer NOT NULL DEFAULT 0,
            outcome text NOT NULL,
            dataset_version text)""",
        "CREATE INDEX demo_turns_at ON aiffel.demo_turns (at)",
        """CREATE TABLE aiffel.demo_tool_calls (
            id bigserial PRIMARY KEY,
            turn_id uuid NOT NULL,
            seq integer NOT NULL,
            tool text NOT NULL,
            arguments jsonb NOT NULL,
            result text NOT NULL,
            status text NOT NULL,
            duration_ms integer NOT NULL,
            at timestamptz NOT NULL DEFAULT now())""",
        "CREATE INDEX demo_tool_calls_turn ON aiffel.demo_tool_calls (turn_id, seq)",
        """CREATE TABLE aiffel.demo_budget_days (
            day date PRIMARY KEY,
            spent_eur numeric(12, 6) NOT NULL DEFAULT 0)""",
        """CREATE TABLE aiffel.demo_exports (
            day date PRIMARY KEY,
            object text NOT NULL,
            turns integer NOT NULL,
            sha256 text NOT NULL,
            at timestamptz NOT NULL DEFAULT now())""",
        """GRANT SELECT, INSERT, UPDATE, DELETE ON aiffel.demo_state, aiffel.demo_turns,
            aiffel.demo_tool_calls, aiffel.demo_budget_days, aiffel.demo_exports TO aiffel_app""",
        "GRANT USAGE ON SEQUENCE aiffel.demo_tool_calls_id_seq TO aiffel_app",
    ],
    [
        # Utilisateurs créés pour les visiteurs : supprimés à chaque rechargement.
        """CREATE TABLE aiffel.demo_visitors (
            user_id uuid PRIMARY KEY REFERENCES aiffel.users (id) ON DELETE CASCADE,
            channel text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now())""",
        "GRANT SELECT, INSERT, DELETE ON aiffel.demo_visitors TO aiffel_app",
    ],
]


def upgrade(url: str) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('aiffel_demo.migrations'))"))
            conn.execute(
                text("CREATE TABLE IF NOT EXISTS aiffel.demo_schema_version (version integer)")
            )
            current = conn.execute(
                text("SELECT coalesce(max(version), 0) FROM aiffel.demo_schema_version")
            ).scalar_one()
            for version, statements in enumerate(VERSIONS, start=1):
                if version <= current:
                    continue
                for statement in statements:
                    conn.execute(text(statement))
                conn.execute(
                    text("INSERT INTO aiffel.demo_schema_version VALUES (:v)"), {"v": version}
                )
    finally:
        engine.dispose()
