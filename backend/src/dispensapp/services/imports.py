"""Queue of links to import. The scraping and LLM work happens in the importer container."""

import re
from datetime import timedelta
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

from sqlmodel import Session, col, or_, select

from ..models import ImportJob, ImportStatus, utcnow

# A running job older than this belongs to a worker that died: hand it out again.
LEASE = timedelta(minutes=15)
MAX_ATTEMPTS = 3

_URL = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|igsh|igshid|si|mc_cid|mc_eid)$", re.IGNORECASE)
_YOUTUBE_ID = re.compile(r"^[\w-]{11}$")


def normalize_url(raw: str) -> str:
    """Extract the link from share text and drop what makes one page look like many."""
    match = _URL.search(raw)
    candidate = match.group(0).rstrip(".,;)") if match else f"https://{raw.strip()}"
    parts = urlsplit(candidate)
    host = (parts.hostname or "").lower()
    if " " in candidate or "." not in host or parts.username or parts.password:
        raise ValueError("invalid link")

    if video_id := _youtube_id(host, parts.path, parts.query):
        return f"https://www.youtube.com/watch?v={video_id}"

    netloc = f"{host}:{parts.port}" if parts.port else host
    social = host.endswith(("tiktok.com", "instagram.com"))
    params = parse_qsl(parts.query, keep_blank_values=True)
    query = "" if social else urlencode([(k, v) for k, v in params if not _TRACKING.match(k)])
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", query, ""))


def _youtube_id(host: str, path: str, query: str) -> str | None:
    segments = [s for s in path.split("/") if s]
    candidate = None
    if host == "youtu.be" and segments:
        candidate = segments[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if len(segments) == 2 and segments[0] in {"shorts", "live", "embed"}:
            candidate = segments[1]
        elif segments == ["watch"]:
            candidate = parse_qs(query).get("v", [""])[0]
    return candidate if candidate and _YOUTUBE_ID.match(candidate) else None


def find_open(session: Session, url: str) -> ImportJob | None:
    open_states = (ImportStatus.queued, ImportStatus.running)
    stmt = select(ImportJob).where(ImportJob.url == url, col(ImportJob.status).in_(open_states))
    return session.exec(stmt).first()


def claim_next(session: Session, recover: bool = False) -> ImportJob | None:
    """Lease the oldest waiting job. Safe without locking: there is a single worker.

    A worker that just started passes `recover`: whatever is still running was lost with
    its predecessor, so there is no need to wait for the lease to expire.
    """
    cutoff = utcnow() if recover else utcnow() - LEASE
    while True:
        job = session.exec(
            select(ImportJob)
            .where(
                or_(
                    ImportJob.status == ImportStatus.queued,
                    (ImportJob.status == ImportStatus.running) & (col(ImportJob.updated_at) < cutoff),
                )
            )
            .order_by(col(ImportJob.id))
        ).first()
        if job is None:
            return None
        job.updated_at = utcnow()
        if job.attempts >= MAX_ATTEMPTS:
            job.status = ImportStatus.failed
            job.error = "Importazione interrotta più volte."
        else:
            job.status = ImportStatus.running
            job.attempts += 1
        session.add(job)
        session.commit()
        if job.status == ImportStatus.running:
            return job
