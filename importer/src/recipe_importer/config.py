"""Runtime configuration from environment variables."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    app_url: str
    app_token: str
    # Any OpenAI-compatible endpoint: the local llama.cpp container or a hosted provider.
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout: float
    # OpenAI-compatible speech-to-text, for videos without captions. Optional.
    stt_base_url: str | None
    stt_model: str


def load_settings() -> Settings:
    env = os.environ
    return Settings(
        app_url=env.get("DISPENSAPP_URL", "http://dispensapp:8000").rstrip("/"),
        app_token=env["DISPENSAPP_IMPORTER_TOKEN"],
        llm_base_url=env.get("LLM_BASE_URL", "http://llama:8080/v1").rstrip("/"),
        llm_api_key=env.get("LLM_API_KEY") or "local",
        llm_model=env.get("LLM_MODEL", "gemma-4-E4B"),
        llm_timeout=float(env.get("LLM_TIMEOUT_SEC", "600")),
        stt_base_url=(env.get("STT_BASE_URL") or "").rstrip("/") or None,
        stt_model=env.get("STT_MODEL", "deepdml/faster-whisper-large-v3-turbo-ct2"),
    )
