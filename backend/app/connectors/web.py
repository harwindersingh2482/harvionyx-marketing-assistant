"""Safe website fetching (SSRF-guarded) and social-profile extraction."""

from __future__ import annotations

import html
import ipaddress
import re
import socket
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import httpx

from app.connectors.base import ConnectorError, user_agent

MAX_BYTES = 1_500_000
MAX_REDIRECTS = 3
IG_RESERVED = {
    "p", "reel", "reels", "explore", "accounts", "stories", "tv", "about", "developer",
    "legal", "direct", "web", "privacy", "help", "instagram",
}


@dataclass
class SiteProfile:
    url: str
    title: str = ""
    description: str = ""
    text: str = ""
    instagram: str = ""
    youtube: str = ""
    linkedin: str = ""
    links: list[str] = field(default_factory=list)


def is_public_host(host: str) -> bool:
    """True only if every resolved address is a public, routable IP."""
    if not host or host.lower() in {"localhost"} or host.lower().endswith(".local"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def validate_public_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise ConnectorError("only http(s) URLs are allowed")
    if parsed.username or parsed.password:
        raise ConnectorError("credentials in URLs are not allowed")
    if parsed.port not in (None, 80, 443):
        raise ConnectorError("non-standard ports are not allowed")
    if not is_public_host(parsed.hostname or ""):
        raise ConnectorError("URL does not resolve to a public address")
    return parsed.geturl()


def safe_fetch(url: str, timeout: float = 15.0) -> tuple[str, str]:
    """Fetch an HTML page from a public host. Returns (final_url, text)."""
    current = url if "://" in url else f"https://{url}"
    for _ in range(MAX_REDIRECTS + 1):
        current = validate_public_url(current)
        try:
            with httpx.stream(
                "GET", current, headers={"User-Agent": user_agent()}, timeout=timeout,
                follow_redirects=False,
            ) as resp:
                if resp.is_redirect:
                    current = urljoin(current, resp.headers.get("location", ""))
                    continue
                if resp.status_code >= 400:
                    raise ConnectorError(f"website returned HTTP {resp.status_code}")
                ctype = resp.headers.get("content-type", "")
                if "html" not in ctype and "xml" not in ctype and ctype:
                    raise ConnectorError("not an HTML page")
                chunks, size = [], 0
                for chunk in resp.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        break
                    chunks.append(chunk)
                return current, b"".join(chunks).decode(resp.encoding or "utf-8", "replace")
        except httpx.HTTPError as exc:
            raise ConnectorError(f"website fetch failed: {type(exc).__name__}") from exc
    raise ConnectorError("too many redirects")


def _most_common(values: list[str]) -> str:
    return Counter(values).most_common(1)[0][0] if values else ""


def extract_profile(url: str, page: str) -> SiteProfile:
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    desc = re.search(
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)', page, re.I
    ) or re.search(r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']*)', page, re.I)

    ig = [
        m for m in re.findall(r"instagram\.com/([A-Za-z0-9_.]{1,30})(?=[/\"'?#\s]|$)", page, re.I)
        if m.lower() not in IG_RESERVED
    ]
    yt = re.findall(r"youtube\.com/(@[A-Za-z0-9_.\-]{2,100}|channel/UC[A-Za-z0-9_-]{20,})", page)
    li = re.findall(r"linkedin\.com/company/([A-Za-z0-9_\-%]+)", page, re.I)

    text = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", page, flags=re.I | re.S)
    text = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))).strip()

    youtube = _most_common(yt)
    return SiteProfile(
        url=url,
        title=html.unescape(title.group(1).strip())[:200] if title else "",
        description=html.unescape(desc.group(1).strip())[:500] if desc else "",
        text=text[:3000],
        instagram=_most_common(ig),
        youtube=youtube.removeprefix("channel/"),
        linkedin=f"https://www.linkedin.com/company/{_most_common(li)}" if li else "",
    )


class WebClient:
    name = "web"

    def profile(self, url: str) -> SiteProfile:
        final_url, page = safe_fetch(url)
        return extract_profile(final_url, page)
