"""Configuration d'Aiffel, lue depuis l'environnement (préfixe ``AIFFEL_``)."""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AIFFEL_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "production"] = "dev"
    log_level: str = "INFO"
    public_base_url: str = "http://localhost:8000"
    # Code source proposé aux utilisateurs (AGPL, article 13) : une version modifiée hébergée
    # indique son propre dépôt ; ``commit`` (AIFFEL_COMMIT) vise le commit déployé.
    source_url: str = ""
    commit: str = ""
    pairing_code_ttl_minutes: int = 15
    # Lyvre (comptabilité, T4) : adresse proposée et domaines acceptés pour l'installation.
    lyvre_default_url: str = "https://app.lyvre.org"
    lyvre_allowed_domains: tuple[str, ...] = ("lyvre.org",)
    # Fourmy (gestion de la ferme, T2) : domaines acceptés pour l'installation ; vide (mode libre) :
    # toute adresse https qui ne désigne que des adresses IP publiques.
    fourmy_allowed_domains: tuple[str, ...] = ()
    # Adresse proposée sur la page de raccordement (vide : l'exploitant la saisit).
    fourmy_default_url: str = ""

    # Moteur d'agent (A4). Modèle et effort modifiables sans toucher au code (NF-SOB).
    # Fournisseur : « anthropic » (API directe) ou « openrouter » (Mistral, DeepSeek, Qwen…).
    llm_provider: Literal["anthropic", "openrouter"] = "anthropic"
    llm_model: str = "claude-opus-5-5"
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    llm_max_tokens: int = 16000
    agent_max_iterations: int = 8
    lexicon_mcp_url: str = "https://lexicon.osfarm.org/mcp"

    # Vocal (A6) : faster-whisper local, configuration reprise de Duke.
    stt_enabled: bool = True
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_language: str = "fr"
    whisper_cache_dir: str | None = None
    voice_max_seconds: int = 180

    # Photos : identification des maladies et des plantes par Pl@ntNet (clé de la plateforme).
    plantnet_base_url: str = "https://my-api.plantnet.org"
    photo_max_bytes: int = 10 * 1024 * 1024

    # Secrets : SecretStr empêche leur affichage dans les logs et les repr.
    # Connexion applicative (rôle aiffel_app, soumis à la RLS).
    database_url: SecretStr | None = None
    # Connexion des migrations (propriétaire du schéma) ; par défaut la même que database_url.
    migration_database_url: SecretStr | None = None
    master_key: SecretStr | None = None
    hash_salt: SecretStr | None = None
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = Field(
        None,
        validation_alias=AliasChoices(
            "AIFFEL_OPENROUTER_API_KEY", "OPENROUTER_API_KEY", "OPEN_ROUTEUR_API_KEY"
        ),
    )
    plantnet_api_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("AIFFEL_PLANTNET_API_KEY", "PLANTNET_API_KEY")
    )

    @field_validator(
        "database_url",
        "migration_database_url",
        "master_key",
        "hash_salt",
        "telegram_bot_token",
        "telegram_webhook_secret",
        "anthropic_api_key",
        "openrouter_api_key",
        "plantnet_api_key",
        mode="before",
    )
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        # « AIFFEL_X= » dans .env vaut « non défini » : un secret vide activerait sinon le
        # webhook Telegram en acceptant les requêtes sans en-tête secret.
        if isinstance(value, str) and not value.strip():
            return None
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
