"""Réglages de la démo, lus dans l'environnement (jamais dans le dépôt ni dans la base)."""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DemoSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    # Instance de démonstration : sans ce drapeau, l'extension ne fait rien.
    aiffel_demo: bool = False
    # Fourmy de la démo (demo.fourmy.org) et clé d'API de Duke (fmy_…), la même que celle que le
    # chargeur de Fourmy enregistre (FOURMY_DEMO_API_KEY).
    demo_fourmy_url: str = "https://demo.fourmy.org"
    fourmy_demo_api_key: SecretStr | None = None
