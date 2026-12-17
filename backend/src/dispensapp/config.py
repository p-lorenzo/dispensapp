"""Runtime configuration, read once from environment variables."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    # Servings the household usually cooks; recipes are scaled to this by default.
    household_servings: int
    # Set to false only for plain-HTTP local development.
    cookie_secure: bool
    session_days: int
    # Built frontend (SvelteKit static output). Not served when missing.
    static_dir: Path | None
    # Shared secret of the recipe-importer worker. Link import is disabled when missing.
    importer_token: str | None
    # Header carrying the real client address, set by a trusted proxy (e.g. CF-Connecting-IP).
    client_ip_header: str | None
    # Serve /docs and /openapi.json.
    api_docs: bool

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.data_dir / 'dispensapp.db'}"

    @property
    def images_dir(self) -> Path:
        return self.data_dir / "images"


def _bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache
def get_settings() -> Settings:
    static = os.environ.get("DISPENSAPP_STATIC_DIR")
    return Settings(
        data_dir=Path(os.environ.get("DISPENSAPP_DATA_DIR", "./data")).resolve(),
        household_servings=int(os.environ.get("DISPENSAPP_HOUSEHOLD_SERVINGS", "2")),
        cookie_secure=_bool(os.environ.get("DISPENSAPP_COOKIE_SECURE", "true")),
        session_days=int(os.environ.get("DISPENSAPP_SESSION_DAYS", "180")),
        static_dir=Path(static).resolve() if static else None,
        importer_token=os.environ.get("DISPENSAPP_IMPORTER_TOKEN") or None,
        client_ip_header=os.environ.get("DISPENSAPP_CLIENT_IP_HEADER") or None,
        api_docs=_bool(os.environ.get("DISPENSAPP_API_DOCS", "false")),
    )
