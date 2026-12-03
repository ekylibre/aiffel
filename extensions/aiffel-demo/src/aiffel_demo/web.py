"""Chat web de la démo (lot W3.5) : page ``/demo``, questions, fil public des échanges.

- Le visiteur est porté par un cookie signé (HMAC) : un identifiant aléatoire, canal ``web``,
  traité par le répartiteur du cœur comme un compte Telegram (identité, puis visiteur).
- ``POST /demo/api/start`` montre l'avertissement et inscrit le visiteur ; ``POST
  /demo/api/messages`` pose une question (réponse dans la réponse HTTP) ; ``GET /demo/api/feed``
  donne les 50 derniers échanges, tous canaux, visiteurs pseudonymisés (la page l'interroge
  régulièrement).
- Garde-fous : en-tête ``X-Demo`` exigé sur les POST (pas d'envoi depuis un autre site sans
  pré-vérification CORS), une question à la fois par visiteur, quota horaire, 2000 caractères.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aiffel.channels.base import InboundKind, InboundMessage, OutboundMessage
from aiffel.db.session import global_session
from aiffel.extensions import Dispatch

COOKIE = "aiffel_demo"
CHANNEL = "web"
MAX_CHARS = 2000
PAGE = (Path(__file__).with_name("demo.html")).read_text(encoding="utf-8")


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_CHARS)


class Signer:
    def __init__(self, key: bytes) -> None:
        self._key = hashlib.sha256(b"aiffel-demo-web:" + key).digest()

    def _mac(self, value: str) -> str:
        return hmac.new(self._key, value.encode(), hashlib.sha256).hexdigest()[:32]

    def sign(self, value: str) -> str:
        return f"{value}.{self._mac(value)}"

    def unsign(self, cookie: str | None) -> str | None:
        value, _, mac = (cookie or "").rpartition(".")
        if value and hmac.compare_digest(mac, self._mac(value)):
            return value
        return None


class Limiter:
    """Une question à la fois et ``hourly`` par heure, par visiteur (mémoire du processus)."""

    def __init__(self, hourly: int) -> None:
        self.hourly = hourly
        self._busy: set[str] = set()
        self._recent: dict[str, deque[float]] = defaultdict(deque)

    def acquire(self, visitor: str) -> str | None:
        if visitor in self._busy:
            return "Duke répond encore à votre question précédente."
        now = time.monotonic()
        recent = self._recent[visitor]
        while recent and now - recent[0] > 3600:
            recent.popleft()
        if len(recent) >= self.hourly:
            return "Vous avez posé beaucoup de questions : réessayez dans une heure."
        recent.append(now)
        self._busy.add(visitor)
        return None

    def release(self, visitor: str) -> None:
        self._busy.discard(visitor)


def _replies(messages: list[OutboundMessage]) -> list[dict[str, Any]]:
    return [
        {
            "text": m.text,
            "links": [{"label": b.label, "url": b.url} for row in m.buttons for b in row if b.url],
        }
        for m in messages
    ]


def web_router(
    sessions: async_sessionmaker[AsyncSession],
    dispatch: Dispatch | None,
    key: bytes,
    hourly: int,
    secure: bool,
) -> APIRouter:
    router = APIRouter(prefix="/demo")
    signer, limiter = Signer(key), Limiter(hourly)
    # Pas plus de quatre tours du chat web à la fois (Telegram passe par la file du worker).
    slots = asyncio.Semaphore(4)

    def visitor_of(request: Request) -> str | None:
        return signer.unsign(request.cookies.get(COOKIE))

    def check(x_demo: str | None) -> None:
        if x_demo != "1":
            raise HTTPException(status_code=400, detail="En-tête X-Demo manquant")
        if dispatch is None:
            raise HTTPException(status_code=503, detail="Démo indisponible")

    async def send(visitor: str, kind: InboundKind, **fields: Any) -> list[dict[str, Any]]:
        assert dispatch is not None  # noqa: S101 (vérifié par check)
        message = InboundMessage(
            channel=CHANNEL,
            external_user_id=visitor,
            external_chat_id=visitor,
            kind=kind,
            **fields,
        )
        async with slots:
            return _replies(await dispatch(message))

    @router.get("", response_class=HTMLResponse)
    async def page() -> HTMLResponse:
        return HTMLResponse(
            PAGE,
            headers={
                "Content-Security-Policy": "default-src 'self'; "
                "script-src 'unsafe-inline'; style-src 'unsafe-inline'"
            },
        )

    @router.post("/api/start")
    async def start(
        request: Request, response: Response, x_demo: str | None = Header(default=None)
    ) -> dict[str, Any]:
        check(x_demo)
        visitor = visitor_of(request)
        if visitor is None:
            visitor = secrets.token_urlsafe(18)
            response.set_cookie(
                COOKIE,
                signer.sign(visitor),
                max_age=30 * 86400,
                httponly=True,
                samesite="lax",
                secure=secure,
                path="/demo",
            )
        return {"replies": await send(visitor, InboundKind.COMMAND, command="start")}

    @router.post("/api/messages")
    async def ask(
        question: Question, request: Request, x_demo: str | None = Header(default=None)
    ) -> dict[str, Any]:
        check(x_demo)
        visitor = visitor_of(request)
        if visitor is None:
            raise HTTPException(status_code=401, detail="Commencez par lire l'avertissement")
        if (refusal := limiter.acquire(visitor)) is not None:
            return {"replies": [{"text": refusal, "links": []}]}
        try:
            return {"replies": await send(visitor, InboundKind.TEXT, text=question.text.strip())}
        finally:
            limiter.release(visitor)

    @router.get("/api/feed")
    async def feed() -> dict[str, Any]:
        async with global_session(sessions) as session:
            rows = await session.execute(
                text(
                    "SELECT at, channel, visitor, question, answer FROM aiffel.demo_turns "
                    "WHERE outcome IN ('ok', 'refused') ORDER BY at DESC LIMIT 50"
                )
            )
            items = [
                {
                    "at": at.isoformat(),
                    "channel": channel,
                    "visitor": f"Visiteur {visitor[:4]}",
                    "question": question,
                    "answer": answer,
                }
                for at, channel, visitor, question, answer in rows
            ]
        return {"items": items}

    return router
