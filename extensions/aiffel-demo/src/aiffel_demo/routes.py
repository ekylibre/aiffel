"""Administration de la démo : ``POST /demo/reload`` et ``GET /demo/status``, jeton porteur.

Appelées par l'orchestration (chaque nuit, et à chaque étiquette de demo-data) avec
``AIFFEL_DEMO_ADMIN_TOKEN``. Introuvables (404) sans jeton configuré d'au moins 32 caractères.
"""

from __future__ import annotations

import hmac
import re
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from aiffel_demo.service import DemoService

REF = re.compile(r"^[\w.-]{1,64}$")


def admin_router(service: DemoService) -> APIRouter:
    router = APIRouter(prefix="/demo")
    secret = service.settings.aiffel_demo_admin_token
    token = secret.get_secret_value() if secret else ""

    def authorize(header: str | None) -> None:
        if len(token) < 32:
            raise HTTPException(status_code=404)
        given = (header or "").removeprefix("Bearer ")
        if (
            not header
            or not header.startswith("Bearer ")
            or not hmac.compare_digest(given.encode(), token.encode())
        ):
            raise HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"})

    @router.post("/reload", status_code=202)
    async def reload(
        request: Request, authorization: str | None = Header(default=None)
    ) -> dict[str, Any]:
        authorize(authorization)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        ref = body.get("ref") if isinstance(body, dict) else None
        service.start(ref if isinstance(ref, str) and REF.match(ref) else "latest")
        return service.status.as_dict()

    @router.get("/status")
    async def status(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        authorize(authorization)
        return service.status.as_dict()

    return router
