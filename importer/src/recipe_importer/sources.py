"""Fetch a link and reduce it to the text and facts the LLM has to work on."""

import json
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx
import trafilatura
import yt_dlp
from recipe_scrapers import scrape_html

from . import web
from .config import Settings
from .errors import ImportFailure, Unavailable

MAX_VIDEO_SECONDS = 30 * 60
MAX_TEXT_CHARS = 20_000


@dataclass
class Source:
    source_type: str
    title: str = ""
    language: str = ""
    # Structured pages list ingredients and steps; everything else arrives as free text.
    ingredients: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    text: str = ""
    servings: int | None = None
    minutes: int | None = None
    image_url: str | None = None
    notes: list[str] = field(default_factory=list)


def _host_is(url: str, *domains: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == d or host.endswith(f".{d}") for d in domains)


def _is_cookidoo(url: str) -> bool:
    return bool(re.search(r"(^|\.)cookidoo\.[a-z.]+$", (urlsplit(url).hostname or "").lower()))


def source_type(url: str) -> str:
    if _host_is(url, "youtube.com", "youtu.be"):
        return "youtube"
    if _host_is(url, "tiktok.com"):
        return "tiktok"
    return "instagram" if _host_is(url, "instagram.com") else "web"


def load(url: str, pasted: str | None, settings: Settings) -> Source:
    kind = source_type(url)
    if pasted:
        return Source(kind, text=pasted[:MAX_TEXT_CHARS])
    if kind in {"tiktok", "instagram"}:
        name = "TikTok" if kind == "tiktok" else "Instagram"
        raise ImportFailure(f"{name} richiede il login. Incolla la descrizione del video e riprova.")
    return load_youtube(url, settings) if kind == "youtube" else load_page(url)


# --- web pages --------------------------------------------------------------


def _attempt(getter: Callable[[], Any]) -> Any:
    """recipe-scrapers raises a different exception for every missing field."""
    try:
        return getter()
    except Exception:  # noqa: BLE001
        return None


def _first_int(value: Any, maximum: int) -> int | None:
    match = re.search(r"\d+", str(value or ""))
    number = int(match.group()) if match else 0
    return number if 0 < number <= maximum else None


def _steps(scraper: Any) -> list[str]:
    steps = _attempt(scraper.instructions_list) or []
    # GialloZafferano leaves photo numbers in the text ("il sedano 1 ."); the markup tells them apart.
    if markers := scraper.soup.select(".num-step"):
        for marker in markers:
            marker.decompose()
        clean = [p.get_text() for p in scraper.soup.select(".gz-content-recipe-step > p")]
        if len(clean) == len(steps):
            steps = [re.sub(r"\s+([.,;:)])", r"\1", " ".join(s.split())) for s in clean]
    return [s.strip() for s in steps if s.strip()]


def load_page(url: str) -> Source:
    page = web.fetch_page(url)
    return parse_page(page.text, page.url)


def parse_page(html: str, url: str) -> Source:
    scraper = _attempt(lambda: scrape_html(html, org_url=url, supported_only=False))
    ingredients = [
        " ".join(i.split()) for i in (scraper and _attempt(scraper.ingredients)) or [] if i.strip()
    ]
    if not ingredients:
        text = trafilatura.extract(html, url=url, include_comments=False) or ""
        if len(text) < 80:
            raise ImportFailure("Non ho trovato una ricetta leggibile in questa pagina.")
        meta = trafilatura.extract_metadata(html, default_url=url)
        return Source(
            "web",
            title=(meta and meta.title) or "",
            language=(meta and meta.language) or "",
            text=text[:MAX_TEXT_CHARS],
            image_url=urljoin(url, meta.image) if meta and meta.image else None,
        )

    image = _attempt(scraper.image)
    source = Source(
        "web",
        title=_attempt(scraper.title) or "",
        language=(_attempt(scraper.language) or "").lower(),
        ingredients=ingredients[:80],
        steps=_steps(scraper),
        # Some sites give the yield in grams ("700 g"), which the library reports as servings.
        servings=_first_int(_attempt(scraper.yields), 24),
        minutes=_first_int(_attempt(scraper.total_time), 2880),
        image_url=urljoin(url, image) if image else None,
    )
    if not source.steps:
        where = "su Cookidoo (serve l'abbonamento)" if _is_cookidoo(url) else "nella pagina originale"
        source.notes.append(f"Procedimento non importato: lo trovi {where}.")
    return source


# --- YouTube ----------------------------------------------------------------


def _video_id(url: str) -> str:
    parts = urlsplit(url)
    candidate = parse_qs(parts.query).get("v", [""])[0] or parts.path.rstrip("/").rsplit("/", 1)[-1]
    if not re.fullmatch(r"[\w-]{11}", candidate):
        raise ImportFailure("Il link non porta a un video di YouTube.")
    return candidate


def spoken_language(info: dict) -> str:
    """Language of the original audio. `info["language"]` may name an automatic dub instead."""
    tracks = [f for f in info.get("formats") or [] if f.get("language") and f.get("acodec") != "none"]
    best = max(tracks, key=lambda f: f.get("language_preference") or -1, default=info)
    return (best.get("language") or "").split("-")[0].lower()


def caption_track(info: dict) -> str | None:
    """URL of the captions in the spoken language: human ones first, then automatic.

    Auto-translated tracks are ignored, they only add errors to the original.
    """
    language = spoken_language(info)
    manual = {k: v for k, v in (info.get("subtitles") or {}).items() if k != "live_chat"}
    automatic = info.get("automatic_captions") or {}
    candidates = [manual[k] for k in manual if language and k.split("-")[0] == language]
    # Dubbed videos have one "-orig" track per audio language: the spoken one comes first.
    originals = [k for k in automatic if k.endswith("-orig")]
    originals.sort(key=lambda k: k.split("-")[0] != language)
    candidates += [automatic[k] for k in originals]
    candidates += [automatic[language]] if language in automatic else []
    candidates += list(manual.values())
    for formats in candidates:
        for fmt in formats:
            if fmt.get("ext") == "json3":
                return fmt["url"]
    return None


def captions_text(payload: str) -> str:
    events = json.loads(payload).get("events") or []
    text = "".join(seg.get("utf8", "") for event in events for seg in event.get("segs") or [])
    return " ".join(text.split())


def load_youtube(url: str, settings: Settings) -> Source:
    # Rebuild the link so that yt-dlp only ever sees YouTube, whatever the user pasted.
    url = f"https://www.youtube.com/watch?v={_video_id(url)}"
    options = {
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "cachedir": False,
    }
    try:
        with yt_dlp.YoutubeDL({**options, "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)
            if (info.get("duration") or 0) > MAX_VIDEO_SECONDS:
                raise ImportFailure("Il video dura più di 30 minuti.")
            transcript = ""
            if track := caption_track(info):
                try:
                    transcript = captions_text(ydl.urlopen(track).read().decode("utf-8"))
                except (yt_dlp.networking.exceptions.RequestError, ValueError):
                    transcript = ""
        if not transcript and settings.stt_base_url:
            transcript = _transcribe(url, spoken_language(info), options, settings)
    except yt_dlp.utils.DownloadError as exc:
        raise ImportFailure(
            "YouTube non permette di leggere questo video. Incolla il testo della ricetta e riprova."
        ) from exc

    description = info.get("description") or ""
    text = f"DESCRIZIONE:\n{description[:8000]}\n\nTRASCRIZIONE:\n{transcript[:12000]}"
    return Source(
        "youtube",
        title=info.get("title") or "",
        language=spoken_language(info),
        text=text,
        image_url=info.get("thumbnail"),
    )


def _transcribe(url: str, language: str, options: dict, settings: Settings) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        audio_options = {
            **options,
            "format": f"worstaudio[language^={language}]/worstaudio/worst"
            if language
            else "worstaudio/worst",
            "outtmpl": f"{tmp}/audio.%(ext)s",
            "max_filesize": 100 * 1024 * 1024,
        }
        with yt_dlp.YoutubeDL(audio_options) as ydl:
            ydl.download([url])
        files = list(Path(tmp).iterdir())
        if not files:
            return ""
        try:
            with files[0].open("rb") as audio:
                resp = httpx.post(
                    f"{settings.stt_base_url}/audio/transcriptions",
                    files={"file": (files[0].name, audio)},
                    data={"model": settings.stt_model, "response_format": "json"},
                    timeout=600,
                )
            resp.raise_for_status()
        except httpx.TransportError as exc:
            raise Unavailable("speech-to-text is not reachable") from exc
        except httpx.HTTPStatusError:
            return ""  # the description alone may still be enough
        return resp.json().get("text", "").strip()
