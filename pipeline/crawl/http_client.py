"""Shared HTTP helpers for crawling: rate limiting and robots.txt checks."""

import time
import urllib.robotparser
from urllib.parse import urljoin

import requests

USER_AGENT = "ai-clothing-rec-crawler/0.1 (educational project; contact via repo)"

_MIN_INTERVAL_S = 1.0
_last_request_at: float | None = None


def rate_limited_get(
    session: requests.Session, url: str, *, min_interval_s: float = _MIN_INTERVAL_S, **kwargs
) -> requests.Response:
    """GET url, sleeping as needed so calls are spaced >= min_interval_s apart.

    Applies to every outbound request (robots.txt included), not just product pages.
    """
    global _last_request_at
    now = time.monotonic()
    if _last_request_at is not None:
        wait = min_interval_s - (now - _last_request_at)
        if wait > 0:
            time.sleep(wait)
    response = session.get(url, **kwargs)
    _last_request_at = time.monotonic()
    return response


def check_robots_allowed(session: requests.Session, base_url: str, path: str, user_agent: str) -> bool:
    """Return True if robots.txt (fetched via the rate limiter) allows fetching path."""
    robots_url = urljoin(base_url.rstrip("/") + "/", "robots.txt")
    response = rate_limited_get(session, robots_url, headers={"User-Agent": user_agent}, timeout=10)

    parser = urllib.robotparser.RobotFileParser()
    if response.status_code == 404:
        # No robots.txt at all is treated as "no restrictions stated".
        return True
    response.raise_for_status()
    parser.parse(response.text.splitlines())
    return parser.can_fetch(user_agent, urljoin(base_url.rstrip("/") + "/", path))
