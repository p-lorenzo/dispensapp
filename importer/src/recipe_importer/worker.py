"""Main loop: take a job from dispensapp, process it, report the outcome."""

import base64
import logging
import time

import httpx

from . import llm, sources, web
from .config import Settings, load_settings
from .errors import ImportFailure, Unavailable

log = logging.getLogger("recipe_importer")

POLL_INTERVAL = 4
RETRY_DELAY = 15
UNEXPECTED = "Errore imprevisto durante l'importazione."


def process(job: dict, settings: Settings) -> dict:
    source = sources.load(job["url"], job["text"], settings)
    recipe = llm.extract(source, job["aisles"], job["tags"], job["products"], settings)
    body = {"attempt": job["attempt"], "recipe": recipe}
    if image := web.fetch_image(source.image_url):
        body["image_base64"] = base64.b64encode(image.content).decode()
        body["image_type"] = image.content_type
    return body


def process_with_retry(job: dict, settings: Settings, tries: int = 8) -> dict:
    """Wait out a service that is restarting or loading its model, within the job's lease."""
    for attempt in range(1, tries + 1):
        try:
            return process(job, settings)
        except Unavailable as exc:
            log.warning("job %s: %s (%s/%s)", job["id"], exc, attempt, tries)
            if attempt < tries:
                time.sleep(RETRY_DELAY)
    raise ImportFailure("Il servizio di elaborazione non è disponibile. Riprova più tardi.")


def run_once(app: httpx.Client, settings: Settings, recover: bool = False) -> bool:
    """Handle at most one job. False when there was nothing to do."""
    resp = app.post("/api/imports/claim", params={"recover": recover})
    resp.raise_for_status()
    if resp.status_code == httpx.codes.NO_CONTENT:
        return False
    job = resp.json()
    started = time.monotonic()
    log.info("job %s: %s", job["id"], job["url"])
    try:
        outcome, body = "complete", process_with_retry(job, settings)
    except ImportFailure as exc:
        outcome, body = "fail", {"attempt": job["attempt"], "error": str(exc)}
    except Exception:
        log.exception("job %s: unexpected error", job["id"])
        outcome, body = (
            "fail",
            {"attempt": job["attempt"], "error": UNEXPECTED},
        )
    resp = app.post(f"/api/imports/{job['id']}/{outcome}", json=body)
    if outcome == "complete" and resp.status_code == httpx.codes.UNPROCESSABLE_ENTITY:
        log.error("job %s: recipe rejected: %s", job["id"], resp.text[:500])
        outcome, body = "fail", {"attempt": job["attempt"], "error": UNEXPECTED}
        resp = app.post(f"/api/imports/{job['id']}/fail", json=body)
    resp.raise_for_status()
    log.info("job %s: %s in %.0fs", job["id"], outcome, time.monotonic() - started)
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = load_settings()
    headers = {"Authorization": f"Bearer {settings.app_token}"}
    log.info("using %s at %s", settings.llm_model, settings.llm_base_url)
    with httpx.Client(base_url=settings.app_url, headers=headers, timeout=60) as app:
        recover = True  # jobs left running by a previous instance
        while True:
            try:
                # Leave jobs in the queue while the LLM is off.
                if not llm.is_ready(settings):
                    log.warning("LLM not ready")
                    time.sleep(RETRY_DELAY)
                    continue
                busy = run_once(app, settings, recover)
                recover = False
                if not busy:
                    time.sleep(POLL_INTERVAL)
            except httpx.HTTPError as exc:
                log.warning("dispensapp: %r", exc)
                time.sleep(RETRY_DELAY)


if __name__ == "__main__":
    main()
