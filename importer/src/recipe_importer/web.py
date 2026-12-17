"""HTTP client for untrusted links.

The worker shares a Docker network with unauthenticated services, so a link (or a
redirect, or a DNS answer) must never reach a private address. The check happens on
the resolved IP at connection time, and the connection goes to that same IP.
"""

import ipaddress
import socket
from dataclasses import dataclass

import httpcore
import httpx

from .errors import ImportFailure

MAX_PAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/143.0.0.0 Safari/537.36",
    "Accept-Language": "it-IT,it;q=0.9,en;q=0.5",
}


class BlockedAddress(httpcore.ConnectError):
    pass


def public_address(host: str, port: int) -> str:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise httpcore.ConnectError(str(exc)) from exc
    addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    if not addresses or any(not a.is_global or a.is_multicast for a in addresses):
        raise BlockedAddress(f"{host} is not a public address")
    # Docker bridges usually have no IPv6 route: prefer IPv4.
    return str(min(addresses, key=lambda a: a.version))


class _PublicOnlyBackend(httpcore.SyncBackend):
    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        return super().connect_tcp(public_address(host, port), port, timeout, local_address, socket_options)


def client() -> httpx.Client:
    # trust_env=False: a proxy would do its own DNS resolution and bypass the check.
    transport = httpx.HTTPTransport(trust_env=False)
    transport._pool = httpcore.ConnectionPool(
        ssl_context=httpx.create_ssl_context(trust_env=False), network_backend=_PublicOnlyBackend()
    )
    return httpx.Client(
        transport=transport, headers=_HEADERS, timeout=20, follow_redirects=True, max_redirects=5
    )


@dataclass
class Download:
    content: bytes
    content_type: str
    url: str
    encoding: str | None

    @property
    def text(self) -> str:
        return self.content.decode(self.encoding or "utf-8", errors="replace")


def download(url: str, limit: int) -> Download:
    with client() as http, http.stream("GET", url) as resp:
        resp.raise_for_status()
        body = bytearray()
        for chunk in resp.iter_bytes():
            body += chunk
            if len(body) > limit:
                raise ImportFailure("La pagina è troppo grande.")
        content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
        return Download(bytes(body), content_type, str(resp.url), resp.charset_encoding)


def fetch_page(url: str) -> Download:
    try:
        page = download(url, MAX_PAGE_BYTES)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code in {401, 403, 429, 503}:
            raise ImportFailure(
                f"Il sito ha rifiutato l'accesso ({code}). Incolla il testo della ricetta e riprova."
            ) from exc
        raise ImportFailure(f"La pagina non è disponibile ({code}).") from exc
    except httpx.HTTPError as exc:
        raise ImportFailure("Impossibile raggiungere il link.") from exc
    if page.content_type not in {"text/html", "application/xhtml+xml", ""}:
        raise ImportFailure("Il link non porta a una pagina web.")
    return page


def fetch_image(url: str | None) -> Download | None:
    """Best effort: a missing photo never blocks an import."""
    if not url or not url.startswith(("http://", "https://")):
        return None
    try:
        image = download(url, MAX_IMAGE_BYTES)
    except (httpx.HTTPError, ImportFailure):
        return None
    allowed = {"image/jpeg", "image/png", "image/webp", "image/avif", "image/gif"}
    return image if image.content_type in allowed else None
