"""Generic Open Graph + oEmbed video metadata probing with SSRF protection and strict video evidence checks."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any

import httpx

_MAX_HEAD_BYTES = 65_536
_PROBE_TIMEOUT_S = 2.5

_BILI_BV_RE = re.compile(r"^/video/(BV[A-Za-z0-9]{10})/?$")
_BILI_AV_RE = re.compile(r"^/video/av[0-9]+/?$")
_CCTV_VIDEO_RE = re.compile(r"^/[0-9]{4}/[0-9]{2}/[0-9]{2}/VIDE[A-Za-z0-9]+\.shtml$")
_YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_VIMEO_ID_RE = re.compile(r"^/([0-9]{5,12})/?$")
_BILI_EMBED_ALLOWED_PARAMS: frozenset[str] = frozenset(
    {"bvid", "page", "high_quality", "danmaku", "autoplay"}
)

# Known video platforms: URLs on these hosts MUST match a video-detail path (rejecting news/home pages).
_KNOWN_VIDEO_HOST_CHECKS: dict[str, Any] = {
    "www.bilibili.com": lambda u: bool(_BILI_BV_RE.match(u.path) or _BILI_AV_RE.match(u.path)),
    "bilibili.com": lambda u: bool(_BILI_BV_RE.match(u.path) or _BILI_AV_RE.match(u.path)),
    "m.bilibili.com": lambda u: bool(_BILI_BV_RE.match(u.path) or _BILI_AV_RE.match(u.path)),
    "tv.cctv.com": lambda u: bool(_CCTV_VIDEO_RE.match(u.path)),
    "www.youtube.com": lambda u: u.path == "/watch" and bool(_YT_ID_RE.match(u.params.get("v", ""))),
    "youtube.com": lambda u: u.path == "/watch" and bool(_YT_ID_RE.match(u.params.get("v", ""))),
    "m.youtube.com": lambda u: u.path == "/watch" and bool(_YT_ID_RE.match(u.params.get("v", ""))),
    "youtu.be": lambda u: bool(_YT_ID_RE.match(u.path.strip("/"))),
    "vimeo.com": lambda u: bool(_VIMEO_ID_RE.match(u.path)),
    "www.vimeo.com": lambda u: bool(_VIMEO_ID_RE.match(u.path)),
}


@dataclass(frozen=True)
class VideoProbeResult:
    reachable: bool
    is_video: bool = False
    title: str | None = None
    embed_url: str | None = None
    playable_inline: bool = False
    site_name: str | None = None


def _clean_https(value: Any) -> httpx.URL | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    raw = value.strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    try:
        u = httpx.URL(raw)
        if u.scheme in {"http", "https"} and u.host and not u.userinfo and u.port is None:
            return u.copy_with(scheme="https")
    except httpx.InvalidURL:
        return None
    return None


def classify_known_video_url(url: str) -> bool | None:
    """Return True if URL matches a known platform video-detail page, False if known host but non-video page, None if unknown host."""
    u = _clean_https(url)
    if u is None:
        return False
    check = _KNOWN_VIDEO_HOST_CHECKS.get(u.host.lower())
    if check is None:
        return None
    return bool(check(u))


def derive_verified_embed_url(url: str) -> str | None:
    """First-phase inline playback only enables verified platforms (Bilibili BV player)."""
    u = _clean_https(url)
    if u is None:
        return None
    host = u.host.lower()
    if host in {"www.bilibili.com", "bilibili.com", "m.bilibili.com"}:
        m = _BILI_BV_RE.match(u.path)
        if m:
            bvid = m.group(1)
            part = u.params.get("p", "")
            page = part if re.fullmatch(r"[1-9][0-9]{0,4}", part) else "1"
            return (
                f"https://player.bilibili.com/player.html"
                f"?bvid={bvid}&page={page}&high_quality=1&danmaku=0&autoplay=0"
            )
    return None


def is_valid_embed_url(url: str | None) -> bool:
    """Strictly validate domain, path, video ID, and allowed query parameters."""
    u = _clean_https(url)
    if u is None:
        return False
    if u.host.lower() != "player.bilibili.com" or u.path != "/player.html":
        return False
    params = dict(u.params.multi_items())
    if not set(params.keys()).issubset(_BILI_EMBED_ALLOWED_PARAMS):
        return False
    bvid = params.get("bvid", "")
    if not re.fullmatch(r"BV[A-Za-z0-9]{10}", bvid):
        return False
    page = params.get("page", "1")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", page):
        return False
    return True


class _HeadMetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.og: dict[str, str] = {}
        self.twitter: dict[str, str] = {}
        self.oembed_url: str | None = None
        self._in_title = False
        self.title_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs}
        if t == "title":
            self._in_title = True
        elif t == "meta":
            prop = (amap.get("property") or amap.get("name") or "").strip().lower()
            content = amap.get("content", "").strip()
            if not content:
                return
            if prop.startswith("og:") and prop not in self.og:
                self.og[prop] = content
            elif prop.startswith("twitter:") and prop not in self.twitter:
                self.twitter[prop] = content
        elif t == "link":
            rel = amap.get("rel", "").lower()
            ltype = amap.get("type", "").lower()
            href = amap.get("href", "").strip()
            if "alternate" in rel and "json+oembed" in ltype and href and not self.oembed_url:
                self.oembed_url = href

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title and len(self.title_parts) < 8:
            self.title_parts.append(data)


async def _safe_get_bytes(url: str, *, max_bytes: int = _MAX_HEAD_BYTES) -> tuple[int, dict[str, str], bytes]:
    """Fetch public HTTPS URL with DNS public-IP validation (SSRF safe)."""
    current = url
    for _ in range(3):
        target = _clean_https(current)
        if target is None:
            raise ValueError("invalid URL")
        host = target.raw_host.decode("ascii")
        addresses = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = [ipaddress.ip_address(row[4][0]) for row in addresses]
        if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
            raise ValueError("non-public destination")
        async with httpx.AsyncClient(trust_env=False, timeout=_PROBE_TIMEOUT_S) as client, client.stream(
            "GET",
            target.copy_with(host=str(ips[0])),
            headers={
                "Host": target.netloc.decode("ascii"),
                "User-Agent": "Mozilla/5.0 (compatible; DuxueEduBot/1.0)",
                "Accept": "text/html,application/json;q=0.9,*/*;q=0.5",
            },
            extensions={"sni_hostname": host},
        ) as resp:
            if resp.has_redirect_location:
                current = str(target.join(resp.headers["location"]))
                continue
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                buf.extend(chunk)
                if len(buf) >= max_bytes:
                    break
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status_code, headers, bytes(buf[:max_bytes])
    raise ValueError("too many redirects")


async def probe_video_url(url: str) -> VideoProbeResult:
    """Verify video evidence & reachability; never mark playable_inline=True on HTTP error or timeout."""
    known = classify_known_video_url(url)
    if known is False:
        return VideoProbeResult(reachable=True, is_video=False, playable_inline=False)

    verified_embed = derive_verified_embed_url(url)
    try:
        status, _headers, raw = await asyncio.wait_for(_safe_get_bytes(url), timeout=_PROBE_TIMEOUT_S)
    except Exception:
        # Probe failed/timed out: only known video-detail URLs may pass as unverified external links.
        return VideoProbeResult(
            reachable=bool(known),
            is_video=bool(known),
            embed_url=None,
            playable_inline=False,
        )

    if status in {404, 410, 451}:
        return VideoProbeResult(reachable=False, is_video=False, playable_inline=False)
    if status >= 400:
        # e.g. HTTP 403 anti-bot: playback cannot be verified -> playable_inline MUST be False.
        return VideoProbeResult(
            reachable=bool(known),
            is_video=bool(known),
            embed_url=None,
            playable_inline=False,
        )

    text = raw.decode("utf-8", errors="ignore")
    parser = _HeadMetaParser()
    try:
        parser.feed(text)
    except Exception:
        pass

    title = (
        parser.og.get("og:title")
        or parser.twitter.get("twitter:title")
        or "".join(parser.title_parts).strip()
        or None
    )
    site_name = parser.og.get("og:site_name") or None

    og_type = (parser.og.get("og:type") or "").lower()
    tw_card = (parser.twitter.get("twitter:card") or "").lower()
    has_meta_video = bool(
        "video" in og_type
        or tw_card == "player"
        or parser.twitter.get("twitter:player")
        or parser.og.get("og:video")
        or parser.og.get("og:video:url")
        or parser.og.get("og:video:secure_url")
    )

    oembed_is_video = False
    if not has_meta_video and parser.oembed_url:
        oembed_target = _clean_https(parser.oembed_url)
        if oembed_target:
            try:
                ostatus, _, oraw = await asyncio.wait_for(
                    _safe_get_bytes(str(oembed_target), max_bytes=16_384),
                    timeout=1.5,
                )
                if ostatus == 200:
                    odata = json.loads(oraw.decode("utf-8", errors="ignore"))
                    if isinstance(odata, dict):
                        oembed_is_video = str(odata.get("type") or "").lower() == "video"
                        if not title and isinstance(odata.get("title"), str):
                            title = odata["title"].strip() or None
            except Exception:
                pass

    is_video = bool(known or has_meta_video or oembed_is_video)
    if not is_video:
        return VideoProbeResult(reachable=True, is_video=False, playable_inline=False)

    embed_ok = verified_embed if is_valid_embed_url(verified_embed) else None
    return VideoProbeResult(
        reachable=True,
        is_video=True,
        title=title[:200] if title else None,
        embed_url=embed_ok,
        playable_inline=bool(embed_ok),
        site_name=site_name[:80] if site_name else None,
    )


async def probe_video_batch(urls: list[str]) -> dict[str, VideoProbeResult]:
    if not urls:
        return {}
    results = await asyncio.gather(*(probe_video_url(u) for u in urls), return_exceptions=True)
    out: dict[str, VideoProbeResult] = {}
    for u, r in zip(urls, results, strict=True):
        if isinstance(r, VideoProbeResult):
            out[u] = r
        else:
            known = bool(classify_known_video_url(u))
            out[u] = VideoProbeResult(reachable=known, is_video=known, playable_inline=False)
    return out
