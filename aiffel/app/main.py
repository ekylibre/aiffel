"""Application FastAPI : webhook Telegram et mini web de raccordement."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from aiffel import __version__
from aiffel.app.container import Services, build_services, is_fully_configured
from aiffel.app.fourmy_routes import fourmy_router
from aiffel.app.lyvre_routes import lyvre_router
from aiffel.app.telegram_routes import telegram_router
from aiffel.app.web_routes import llm_key_router, web_router
from aiffel.db.session import make_engine, make_sessionmaker
from aiffel.logging import configure_logging
from aiffel.settings import Settings, get_settings
from aiffel.source import source_url
from aiffel.vault import SecretValue


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    # Code source de la version qui tourne (AGPL, article 13) : lien du pied des pages, ``/source``.
    source = source_url(settings.source_url, settings.commit)

    services: Services | None = build_services(settings) if is_fully_configured(settings) else None
    engine: AsyncEngine | None = services.engine if services else None
    if engine is None and settings.database_url:
        engine = make_engine(settings.database_url.get_secret_value())

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if services is not None:
            await services.aclose()
        elif engine is not None:
            await engine.dispose()

    app = FastAPI(
        title="Aiffel", version=__version__, docs_url=None, redoc_url=None, lifespan=lifespan
    )

    if engine is not None and settings.telegram_webhook_secret is not None:
        app.include_router(
            telegram_router(
                services.sessions if services else make_sessionmaker(engine),
                SecretValue(settings.telegram_webhook_secret.get_secret_value()),
            )
        )
    if services is not None:
        app.include_router(
            web_router(
                services.pairing,
                services.notify_paired,
                secure_cookies=settings.public_base_url.startswith("https://"),
                fourmy_default_url=settings.fourmy_default_url,
            )
        )
        if services.fourmy is not None:
            app.include_router(
                fourmy_router(
                    services.pairing,
                    services.farms,
                    services.fourmy,
                    services.notify,
                    settings.fourmy_default_url,
                    secure_cookies=settings.public_base_url.startswith("https://"),
                )
            )
        if services.lyvre is not None:
            app.include_router(
                lyvre_router(
                    services.pairing,
                    services.farms,
                    services.lyvre,
                    services.notify,
                    settings.lyvre_default_url,
                    secure_cookies=settings.public_base_url.startswith("https://"),
                )
            )
        if services.llm is not None:
            app.include_router(
                llm_key_router(
                    services.pairing,
                    services.farms,
                    services.llm,
                    services.notify,
                    secure_cookies=settings.public_base_url.startswith("https://"),
                )
            )

    for extension in services.extensions if services else []:
        for router in extension.routers:
            app.include_router(router)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/readyz", response_model=None)
    async def readyz() -> dict[str, str] | JSONResponse:
        if engine is None:
            return {"status": "ready", "database": "non configurée"}
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"status": "unavailable", "database": "injoignable"}, 503)
        return {"status": "ready", "database": "ok"}

    @app.get("/source", include_in_schema=False)
    async def source_code() -> RedirectResponse:
        return RedirectResponse(source, status_code=302)

    return app


app = create_app()
