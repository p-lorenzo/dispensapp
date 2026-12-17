"""Login throttling, kept in memory: the app runs as a single worker (see events.py)."""

import ipaddress
import threading
import time
from collections import deque

WINDOW_SECONDS = 15 * 60
MAX_PER_CLIENT = 10
# Much higher than the client limit: it slows down guesses spread over many addresses
# without letting a single stranger lock someone out.
MAX_PER_ACCOUNT = 50


def client_key(address: str) -> str:
    """One key per IPv4 address or IPv6 /64, which is what a single customer is assigned."""
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


class LoginThrottle:
    def __init__(self) -> None:
        self._attempts: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def acquire(self, client: str, account: str) -> int:
        """Record an attempt. Returns 0 when allowed, else the seconds to wait.

        Attempts count before the password is checked, so parallel requests cannot
        slip past the limit; `release` gives the slot back after a successful login.
        """
        now = time.monotonic()
        limits = {("client", client): MAX_PER_CLIENT, ("account", account): MAX_PER_ACCOUNT}
        with self._lock:
            self._prune(now)
            waits = [
                self._attempts[key][0] + WINDOW_SECONDS - now
                for key, limit in limits.items()
                if len(self._attempts.get(key, ())) >= limit
            ]
            if waits:
                return int(max(waits)) + 1
            for key in limits:
                self._attempts.setdefault(key, deque()).append(now)
            return 0

    def release(self, client: str, account: str) -> None:
        with self._lock:
            for key in (("client", client), ("account", account)):
                if attempts := self._attempts.get(key):
                    attempts.pop()

    def _prune(self, now: float) -> None:
        for key, attempts in list(self._attempts.items()):
            while attempts and attempts[0] <= now - WINDOW_SECONDS:
                attempts.popleft()
            if not attempts:
                del self._attempts[key]
