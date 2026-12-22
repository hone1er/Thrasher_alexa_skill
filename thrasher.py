"""Feed fetching, HTML fallback scraping, and video stream resolution for Thrasher Magazine."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
import html
import logging
import re
import threading
import time
from typing import Any, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
import requests

logger = logging.getLogger(__name__)

THRASHER_BASE_URL = "https://www.thrashermagazine.com"
THRASHER_RSS_URL = "https://www.thrashermagazine.com/articles/videos/?format=feed&type=rss"
THRASHER_VIDEOS_URL = "https://www.thrashermagazine.com/articles/videos/"
THRASHER_FALLBACK_IMAGE_URL = (
    "https://www.thrashermagazine.com/templates/thrasher_protostar/images/16X9_thrasherLogo.jpg"
)
JWPLAYER_MEDIA_URL_TEMPLATE = "https://cdn.jwplayer.com/v2/media/{media_id}"
USER_AGENT = "Mozilla/5.0 (compatible; ThrasherAlexaSkill/2.0; +https://www.thrashermagazine.com)"
REQUEST_TIMEOUT_SECONDS = 5
CACHE_TTL_SECONDS = 300
MAX_VIDEOS = 10
MAX_VIDEO_HEIGHT = 720

_HERO_VIDEO_PROVIDER_RE = re.compile(
    r'"hero(?:VideoProvider|_video_provider)"\s*:\s*"([^"]+)"',
    re.IGNORECASE,
)
_HERO_VIDEO_ID_RE = re.compile(
    r'"hero(?:VideoId|_video_id)"\s*:\s*"([A-Za-z0-9]+)"',
    re.IGNORECASE,
)
_EMBED_OOYALA_ID_RE = re.compile(
    r'Embed\.php\?[^"\'\\]*ooyalaId=([A-Za-z0-9]+)',
    re.IGNORECASE,
)
_JW_CDN_ID_RE = re.compile(
    r"cdn\.jwplayer\.com/(?:players|v2/media|manifests)/([A-Za-z0-9]+)",
    re.IGNORECASE,
)
_DIRECT_MEDIA_RE = re.compile(r"\.(?:mp4|m3u8)(?:\?|#|$)", re.IGNORECASE)
_YOUTUBE_RE = re.compile(
    r"(?:youtube(?:-nocookie)?\.com/embed/|youtu\.be/)([A-Za-z0-9_-]{11})",
    re.IGNORECASE,
)
_VIMEO_RE = re.compile(r"player\.vimeo\.com/video/(\d+)", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_MEDIUM_IMAGE_SUFFIX_RE = re.compile(r"_M\.jpg$", re.IGNORECASE)

_cache_lock = threading.Lock()
_feed_cache: Optional[tuple[float, list["VideoEntry"]]] = None
_stream_cache: dict[str, tuple[float, "VideoStream"]] = {}


class ThrasherFetchError(RuntimeError):
    """Raised when Thrasher videos cannot be fetched from either RSS or HTML."""


@dataclass(frozen=True)
class VideoEntry:
    """Metadata describing a Thrasher Magazine video post."""

    title: str
    description: str
    article_url: str
    thumbnail_url: str
    large_image_url: str
    published_date: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VideoEntry":
        return cls(
            title=str(data.get("title", "")),
            description=str(data.get("description", "")),
            article_url=str(data.get("article_url", "")),
            thumbnail_url=str(data.get("thumbnail_url") or THRASHER_FALLBACK_IMAGE_URL),
            large_image_url=str(data.get("large_image_url") or THRASHER_FALLBACK_IMAGE_URL),
            published_date=str(data.get("published_date", "")),
        )


@dataclass(frozen=True)
class VideoStream:
    """Resolved playback information for a Thrasher video article."""

    playable: bool
    stream_url: Optional[str]
    provider: str
    article_url: str
    external_url: Optional[str] = None
    poster_url: Optional[str] = None
    duration_seconds: Optional[int] = None
    mime_type: Optional[str] = None


def clean_text(raw: str) -> str:
    """Decode (potentially double-escaped) HTML entities and normalize whitespace."""
    if not raw:
        return ""
    text = raw
    for _ in range(2):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    text = text.replace("\xa0", " ")
    return _WHITESPACE_RE.sub(" ", text).strip()


def format_pub_date(raw: str) -> str:
    """Format an RSS RFC 2822 or MM/DD/YYYY date string as 'Month D, YYYY'."""
    cleaned = clean_text(raw)
    if not cleaned:
        return ""
    try:
        dt = parsedate_to_datetime(cleaned)
        return f"{dt.strftime('%B')} {dt.day}, {dt.year}"
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.strptime(cleaned, "%m/%d/%Y")
        return f"{dt.strftime('%B')} {dt.day}, {dt.year}"
    except ValueError:
        return cleaned


def _ensure_https(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme == "http":
        return urlunsplit(("https", parts.netloc, parts.path, parts.query, parts.fragment))
    return url


def _normalize_article_url(raw_url: str) -> str:
    joined = urljoin(THRASHER_BASE_URL, raw_url.strip())
    return _ensure_https(joined)


def normalize_image_urls(src: Optional[str]) -> tuple[str, str]:
    """Return (thumbnail_url, large_image_url) upgraded to HTTPS with fallback."""
    if not src or not src.strip():
        return (THRASHER_FALLBACK_IMAGE_URL, THRASHER_FALLBACK_IMAGE_URL)
    resolved = _ensure_https(urljoin(THRASHER_BASE_URL, src.strip()))
    parts = urlsplit(resolved)
    if _MEDIUM_IMAGE_SUFFIX_RE.search(parts.path):
        large_path = _MEDIUM_IMAGE_SUFFIX_RE.sub("_XL.jpg", parts.path)
        large_url = urlunsplit((parts.scheme, parts.netloc, large_path, parts.query, parts.fragment))
    else:
        large_url = resolved
    return (resolved, large_url)


def parse_rss_feed(xml_text: str, limit: int = MAX_VIDEOS) -> list[VideoEntry]:
    """Parse Thrasher's RSS 2.0 video feed into VideoEntry items."""
    root = ET.fromstring(xml_text)
    entries: list[VideoEntry] = []

    for item in root.findall(".//item"):
        if len(entries) >= limit:
            break

        title = clean_text(item.findtext("title") or "")
        raw_link = (item.findtext("link") or "").strip()
        if not title or not raw_link:
            continue

        article_url = _normalize_article_url(raw_link)
        published_date = format_pub_date(item.findtext("pubDate") or "")
        raw_desc = item.findtext("description") or ""
        desc_soup = BeautifulSoup(raw_desc, "html.parser")

        img = desc_soup.find("img")
        img_src = img.get("src") if img and img.has_attr("src") else None
        thumb_url, large_url = normalize_image_urls(str(img_src) if img_src else None)

        intro_node = desc_soup.find(class_="K2FeedIntroText")
        if intro_node is not None:
            description = clean_text(intro_node.get_text())
        else:
            description = clean_text(desc_soup.get_text(" "))

        entries.append(
            VideoEntry(
                title=title,
                description=description,
                article_url=article_url,
                thumbnail_url=thumb_url,
                large_image_url=large_url,
                published_date=published_date,
            )
        )

    return entries


def parse_videos_html(html_text: str, limit: int = MAX_VIDEOS) -> list[VideoEntry]:
    """Fallback parser scoped strictly to Thrasher's main video list."""
    page_soup = BeautifulSoup(html_text, "html.parser")
    items = page_soup.select(".main-content .post-list > li.post-list-item")
    if not items:
        items = page_soup.select(".main-content li.post-list-item")

    entries: list[VideoEntry] = []
    for item in items:
        if len(entries) >= limit:
            break

        title_link = item.select_one("a.post-title-link") or item.select_one("h4.post-title a")
        if title_link is None:
            continue

        raw_href = str(title_link.get("href") or "").strip()
        raw_title = title_link.get_text()
        if not raw_href or not raw_title.strip() or "{{" in raw_href or "{{" in raw_title:
            continue

        title = clean_text(raw_title)
        article_url = _normalize_article_url(raw_href)

        img = item.select_one(".post-thumb-container img")
        img_src = img.get("src") if img and img.has_attr("src") else None
        thumb_url, large_url = normalize_image_urls(str(img_src) if img_src else None)

        desc_node = item.select_one(".post-description")
        description = clean_text(desc_node.get_text()) if desc_node else ""

        date_node = item.select_one(".post-date")
        published_date = format_pub_date(date_node.get_text()) if date_node else ""

        entries.append(
            VideoEntry(
                title=title,
                description=description,
                article_url=article_url,
                thumbnail_url=thumb_url,
                large_image_url=large_url,
                published_date=published_date,
            )
        )

    return entries


def extract_video_source_from_article(html_text: str, article_url: str) -> dict[str, Optional[str]]:
    """Inspect a Thrasher article HTML page and identify its embedded video provider."""
    provider_match = _HERO_VIDEO_PROVIDER_RE.search(html_text)
    hero_provider = provider_match.group(1).lower() if provider_match else None

    if hero_provider is None or hero_provider == "jw":
        hero_id_match = _HERO_VIDEO_ID_RE.search(html_text)
        if hero_id_match:
            return {
                "provider": "jw",
                "media_id": hero_id_match.group(1),
                "external_url": article_url,
            }

    embed_match = _EMBED_OOYALA_ID_RE.search(html_text)
    if embed_match:
        return {
            "provider": "jw",
            "media_id": embed_match.group(1),
            "external_url": article_url,
        }

    jw_cdn_match = _JW_CDN_ID_RE.search(html_text)
    if jw_cdn_match:
        return {
            "provider": "jw",
            "media_id": jw_cdn_match.group(1),
            "external_url": article_url,
        }

    article_soup = BeautifulSoup(html_text, "html.parser")
    for tag in article_soup.select("video[src], video source[src]"):
        src = str(tag.get("src") or "").strip()
        if src.startswith("https://") and _DIRECT_MEDIA_RE.search(src):
            return {
                "provider": "direct",
                "stream_url": src,
                "external_url": article_url,
            }

    youtube_match = _YOUTUBE_RE.search(html_text)
    if youtube_match:
        yt_id = youtube_match.group(1)
        return {
            "provider": "youtube",
            "media_id": yt_id,
            "external_url": f"https://www.youtube.com/watch?v={yt_id}",
        }

    vimeo_match = _VIMEO_RE.search(html_text)
    if vimeo_match:
        vimeo_id = vimeo_match.group(1)
        return {
            "provider": "vimeo",
            "media_id": vimeo_id,
            "external_url": f"https://vimeo.com/{vimeo_id}",
        }

    return {
        "provider": "unknown",
        "media_id": None,
        "external_url": article_url,
    }


def select_best_jw_source(
    jw_payload: dict[str, Any],
    max_height: int = MAX_VIDEO_HEIGHT,
) -> tuple[Optional[str], Optional[str], Optional[str], Optional[int]]:
    """Select the best Alexa-compatible HTTPS stream from a JW Player v2 media payload."""
    playlist = jw_payload.get("playlist")
    if not isinstance(playlist, list) or not playlist:
        return (None, None, None, None)

    item = playlist[0]
    if not isinstance(item, dict):
        return (None, None, None, None)

    raw_poster = item.get("image")
    poster_url = raw_poster if isinstance(raw_poster, str) and raw_poster.startswith("https://") else None

    raw_duration = item.get("duration")
    duration_seconds = int(raw_duration) if isinstance(raw_duration, (int, float)) else None

    sources = item.get("sources")
    if not isinstance(sources, list):
        return (None, None, poster_url, duration_seconds)

    https_sources = [
        source
        for source in sources
        if isinstance(source, dict)
        and isinstance(source.get("file"), str)
        and source["file"].startswith("https://")
    ]

    mp4_sources = [source for source in https_sources if source.get("type") == "video/mp4"]
    if mp4_sources:
        with_height = [
            source for source in mp4_sources if isinstance(source.get("height"), (int, float))
        ]
        if with_height:
            within_limit = [source for source in with_height if source["height"] <= max_height]
            if within_limit:
                chosen = max(within_limit, key=lambda s: (s["height"], s.get("bitrate") or 0))
            else:
                chosen = min(with_height, key=lambda s: (s["height"], s.get("bitrate") or 0))
        else:
            chosen = mp4_sources[0]
        return (chosen["file"], "video/mp4", poster_url, duration_seconds)

    for source in https_sources:
        source_type = str(source.get("type") or "").lower()
        file_url = source["file"]
        if "mpegurl" in source_type or ".m3u8" in file_url.lower():
            return (file_url, "application/vnd.apple.mpegurl", poster_url, duration_seconds)

    return (None, None, poster_url, duration_seconds)


def _build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    return session


def _resolve_redirect(session: requests.Session, stream_url: str) -> str:
    """Resolve JW Player 302 redirects to a direct HTTPS CDN URL when possible."""
    try:
        head_resp = session.head(
            stream_url,
            allow_redirects=True,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        final_url = getattr(head_resp, "url", "") or ""
        if head_resp.status_code < 400 and final_url.startswith("https://"):
            return final_url
    except requests.RequestException as exc:
        logger.warning("HEAD redirect resolution failed for %s: %s", stream_url, exc)
    return stream_url


def fetch_recent_videos(
    session: Optional[requests.Session] = None,
    force_refresh: bool = False,
) -> list[VideoEntry]:
    """Fetch recent Thrasher videos using RSS with HTML fallback and a 5-minute TTL cache."""
    global _feed_cache

    now = time.monotonic()
    if not force_refresh:
        with _cache_lock:
            if _feed_cache is not None and (now - _feed_cache[0]) < CACHE_TTL_SECONDS:
                return list(_feed_cache[1])

    owns_session = session is None
    http = session or _build_session()
    rss_error: Optional[Exception] = None
    html_error: Optional[Exception] = None

    try:
        try:
            rss_resp = http.get(THRASHER_RSS_URL, timeout=REQUEST_TIMEOUT_SECONDS)
            rss_resp.raise_for_status()
            entries = parse_rss_feed(rss_resp.text, limit=MAX_VIDEOS)
            if entries:
                with _cache_lock:
                    _feed_cache = (time.monotonic(), list(entries))
                return entries
            logger.warning("Thrasher RSS feed returned no video entries; falling back to HTML.")
        except (requests.RequestException, ET.ParseError, ValueError) as exc:
            rss_error = exc
            logger.warning("Thrasher RSS feed fetch failed: %s; falling back to HTML.", exc)

        try:
            html_resp = http.get(THRASHER_VIDEOS_URL, timeout=REQUEST_TIMEOUT_SECONDS)
            html_resp.raise_for_status()
            entries = parse_videos_html(html_resp.text, limit=MAX_VIDEOS)
            if entries:
                with _cache_lock:
                    _feed_cache = (time.monotonic(), list(entries))
                return entries
            logger.warning("Thrasher HTML listing returned no video entries.")
        except (requests.RequestException, ValueError) as exc:
            html_error = exc
            logger.warning("Thrasher HTML listing fetch failed: %s", exc)
    finally:
        if owns_session:
            http.close()

    raise ThrasherFetchError(
        f"Unable to fetch Thrasher videos (rss_error={rss_error!r}, html_error={html_error!r})"
    )


def resolve_video_stream(
    article_url: str,
    session: Optional[requests.Session] = None,
    force_refresh: bool = False,
) -> VideoStream:
    """Resolve an article URL into a playable HTTPS VideoStream when available."""
    now = time.monotonic()
    if not force_refresh:
        with _cache_lock:
            cached = _stream_cache.get(article_url)
            if cached is not None and (now - cached[0]) < CACHE_TTL_SECONDS:
                return cached[1]

    owns_session = session is None
    http = session or _build_session()
    try:
        article_resp = http.get(article_url, timeout=REQUEST_TIMEOUT_SECONDS)
        article_resp.raise_for_status()
        source_info = extract_video_source_from_article(article_resp.text, article_url)
        provider = source_info["provider"] or "unknown"
        external_url = source_info.get("external_url") or article_url

        if provider == "jw" and source_info.get("media_id"):
            media_id = source_info["media_id"]
            jw_url = JWPLAYER_MEDIA_URL_TEMPLATE.format(media_id=media_id)
            try:
                jw_resp = http.get(jw_url, timeout=REQUEST_TIMEOUT_SECONDS)
                jw_resp.raise_for_status()
                jw_payload = jw_resp.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning("JW Player lookup failed for %s: %s", media_id, exc)
                result = VideoStream(
                    playable=False,
                    stream_url=None,
                    provider="jw",
                    article_url=article_url,
                    external_url=external_url,
                )
            else:
                stream_url, mime_type, poster_url, duration_seconds = select_best_jw_source(
                    jw_payload, max_height=MAX_VIDEO_HEIGHT
                )
                if stream_url:
                    resolved_url = _resolve_redirect(http, stream_url)
                    result = VideoStream(
                        playable=True,
                        stream_url=resolved_url,
                        provider="jw",
                        article_url=article_url,
                        external_url=external_url,
                        poster_url=poster_url,
                        duration_seconds=duration_seconds,
                        mime_type=mime_type,
                    )
                else:
                    result = VideoStream(
                        playable=False,
                        stream_url=None,
                        provider="jw",
                        article_url=article_url,
                        external_url=external_url,
                        poster_url=poster_url,
                        duration_seconds=duration_seconds,
                    )
        elif provider == "direct" and source_info.get("stream_url"):
            direct_url = source_info["stream_url"]
            mime_type = (
                "application/vnd.apple.mpegurl" if ".m3u8" in direct_url.lower() else "video/mp4"
            )
            result = VideoStream(
                playable=True,
                stream_url=direct_url,
                provider="direct",
                article_url=article_url,
                external_url=external_url,
                mime_type=mime_type,
            )
        else:
            result = VideoStream(
                playable=False,
                stream_url=None,
                provider=provider,
                article_url=article_url,
                external_url=external_url,
            )
    finally:
        if owns_session:
            http.close()

    with _cache_lock:
        _stream_cache[article_url] = (time.monotonic(), result)
    return result


def clear_caches() -> None:
    """Clear in-memory feed and video stream caches (primarily for testing)."""
    global _feed_cache
    with _cache_lock:
        _feed_cache = None
        _stream_cache.clear()
