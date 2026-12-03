"""Export quotidien du journal vers S3 : signature, objet du jour, une seule fois, purge."""

import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.db.session import global_session
from aiffel_demo.__main__ import candidates
from aiffel_demo.export import PARIS, Exporter, bounds, decode, object_key
from aiffel_demo.s3 import EMPTY_SHA256, S3Client, sign_v4

Sessions = async_sessionmaker[AsyncSession]


def test_signature_matches_the_aws_example() -> None:
    # Exemple « GET Object » de la documentation AWS (Signature Version 4).
    auth = sign_v4(
        method="GET",
        host="examplebucket.s3.amazonaws.com",
        path="/test.txt",
        query="",
        headers={
            "Range": "bytes=0-9",
            "x-amz-content-sha256": EMPTY_SHA256,
            "x-amz-date": "20130524T000000Z",
        },
        payload_sha256=EMPTY_SHA256,
        access_key="AKIAIOSFODNN7EXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",  # noqa: S106 (clé d'exemple AWS)
        region="us-east-1",
        amz_date="20130524T000000Z",
    )
    assert auth == (
        "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date, "
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )


def test_day_bounds_and_key_follow_paris_time() -> None:
    start, end = bounds(date(2026, 7, 14))
    assert start == datetime(2026, 7, 13, 22, tzinfo=UTC) and end - start == timedelta(days=1)
    assert object_key("conversations/", date(2026, 7, 4)) == "conversations/2026/07/04.jsonl.gz"


def wait_for_port(container: object) -> None:
    import socket
    import time

    host = container.get_container_host_ip()  # type: ignore[attr-defined]
    port = int(container.get_exposed_port(7070))  # type: ignore[attr-defined]
    for _ in range(100):
        try:
            socket.create_connection((host, port), timeout=1).close()
            return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError("serveur S3 de test injoignable")


@pytest.fixture(scope="module")
def s3_server() -> Iterator[str]:
    from testcontainers.core.container import DockerContainer

    # Versity Gateway : serveur S3 léger qui vérifie les signatures SigV4.
    container = (
        DockerContainer("versity/versitygw:latest")
        .with_env("ROOT_ACCESS_KEY", "demo-access")
        .with_env("ROOT_SECRET_KEY", "demo-secret-key")
        .with_command("posix /tmp")
        .with_exposed_ports(7070)
    )
    with container:
        wait_for_port(container)
        yield f"http://{container.get_container_host_ip()}:{container.get_exposed_port(7070)}"


async def _turn(session: AsyncSession, at: datetime, question: str) -> uuid.UUID:
    turn = uuid.uuid4()
    await session.execute(
        text(
            "INSERT INTO aiffel.demo_turns (id, at, channel, visitor, question, answer, model, "
            "outcome, tool_calls) VALUES (:id, :at, 'web', 'v', :q, 'R.', 'm', 'ok', 1)"
        ),
        {"id": turn, "at": at, "q": question},
    )
    await session.execute(
        text(
            "INSERT INTO aiffel.demo_tool_calls (turn_id, seq, tool, arguments, result, status, "
            "duration_ms) VALUES (:t, 0, 'fourmy_proposer_intervention', '{\"type\": \"Semis\"}', "
            "'ok', 'ok', 10)"
        ),
        {"t": turn},
    )
    return turn


async def test_export_once_then_purge(app_sessions: Sessions, s3_server: str) -> None:
    day = date(2026, 11, 2)
    noon = datetime(2026, 11, 2, 12, tzinfo=PARIS)
    async with global_session(app_sessions) as session:
        await session.execute(text("DELETE FROM aiffel.demo_exports"))
        await _turn(session, noon, "Semis du Petit champ")
        await _turn(session, noon + timedelta(hours=13), "Le lendemain (hors du jour)")

    async with httpx.AsyncClient() as http:
        s3 = S3Client(http, s3_server, "demo", "demo-access", "demo-secret-key")
        await s3.create_bucket()
        exporter = Exporter(app_sessions, s3, "conversations/")
        first = await exporter.export_day(day)
        again = await exporter.export_day(day)
        stored = decode(await s3.get(first.key))

    assert (first.turns, first.skipped, again.skipped) == (1, False, True)
    assert first.key == "conversations/2026/11/02.jsonl.gz" and again.sha256 == first.sha256
    [turn] = stored
    assert turn["question"] == "Semis du Petit champ"
    assert turn["calls"][0]["arguments"] == {"type": "Semis"}
    [candidate] = candidates(stored, "demo 2026-11-02")
    assert candidate["intent"] == "record_intervention" and candidate["review"] is True

    # 31 jours plus tard : le jour exporté est purgé, le lendemain (non exporté) est gardé.
    removed = await exporter.purge(day + timedelta(days=32))
    async with global_session(app_sessions) as session:
        left = await session.scalar(
            text("SELECT count(*) FROM aiffel.demo_turns WHERE question LIKE 'Le lendemain%'")
        )
        calls = await session.scalar(
            text(
                "SELECT count(*) FROM aiffel.demo_tool_calls c WHERE NOT EXISTS "
                "(SELECT 1 FROM aiffel.demo_turns t WHERE t.id = c.turn_id)"
            )
        )
    assert removed == 1 and left == 1 and calls == 0


async def test_a_wrong_secret_is_refused(s3_server: str) -> None:
    from aiffel_demo.s3 import S3Error

    async with httpx.AsyncClient() as http:
        s3 = S3Client(http, s3_server, "demo", "demo-access", "mauvais-secret")
        with pytest.raises(S3Error, match="HTTP 403"):
            await s3.put("conversations/x.jsonl.gz", b"x", "application/gzip")
