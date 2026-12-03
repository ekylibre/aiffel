"""Réglages de la démo, lus dans l'environnement (jamais dans le dépôt ni dans la base)."""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class DemoSettings(BaseSettings):
    # Variable vide (compose : ${VAR:-}) = absente : la valeur par défaut s'applique.
    model_config = SettingsConfigDict(env_file=None, extra="ignore", env_ignore_empty=True)

    # Instance de démonstration : sans ce drapeau, l'extension ne fait rien.
    aiffel_demo: bool = False
    # Fourmy de la démo et clé d'API de Duke (fmy_…), la même que celle que le chargeur de Fourmy
    # enregistre (FOURMY_DEMO_API_KEY).
    demo_fourmy_url: str = "https://demo.fourmy.org"
    fourmy_demo_api_key: SecretStr | None = None
    # Lyvre de la démo et clé de service (lyv_…, lecture) ; sans clé, pas d'outils Lyvre.
    demo_lyvre_url: str = "https://demo.lyvre.org"
    lyvre_demo_service_key: SecretStr | None = None
    # Jeu de démonstration (étiquettes GitHub) et cache local des archives.
    demo_data_repo: str = "ekylibre/demo-data"
    aiffel_demo_cache_dir: Path = Path("/tmp/aiffel-demo")
    # Contact affiché dans l'avertissement aux visiteurs (adresse ou page), facultatif.
    aiffel_demo_contact: str | None = "https://ekylibre.com"
    # Chat web : messages par visiteur et par heure.
    aiffel_demo_web_hourly: int = 30
    # Export quotidien du journal (stockage compatible S3, adressage par chemin). Sans adresse ni
    # clés : pas d'export (et donc pas de purge des tours en base).
    aiffel_s3_endpoint: str | None = None
    aiffel_s3_bucket: str = "demo"
    aiffel_s3_prefix: str = "conversations/"
    aiffel_s3_region: str = "us-east-1"
    aiffel_s3_access_key: SecretStr | None = None
    aiffel_s3_secret_key: SecretStr | None = None
    # Modèle de la ferme de démo (clé du catalogue de /modele : haiku, sonnet, opus…).
    aiffel_demo_model: str = "haiku"
    # Budget d'IA de la démo (clé de la plateforme), en euros par jour (heure de Paris), taux de
    # conversion des prix (en dollars) et prix propres, JSON {"modèle": {"input": …, "output": …,
    # "cache_read": …, "cache_write": …}} en dollars par million de jetons.
    aiffel_demo_daily_eur: float = 1.0
    aiffel_demo_eur_per_usd: float = 0.95
    aiffel_demo_prices: str | None = None
    # Jeton de POST /demo/reload et GET /demo/status (32 caractères au moins, sinon routes fermées).
    aiffel_demo_admin_token: SecretStr | None = None
