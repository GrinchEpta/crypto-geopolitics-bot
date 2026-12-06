"""Multi-source news fetcher: RSS (Crypto, Geopolitics, Macro, Google News), Reddit, CryptoPanic, X bridges."""

from __future__ import annotations

import calendar
import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import email.utils
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import List, Optional

try:
    import feedparser
except ImportError:  # pragma: no cover
    feedparser = None  # type: ignore[assignment]
import requests

from src.config import DEFAULT_RSS_SOURCES, REDDIT_SUBREDDITS, FeedSource, Settings
from src.storage import is_similar_title, make_item_id, normalize_url, title_tokens

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; CryptoGeopoliticsNewsBot/1.0; "
        "+https://github.com/crypto-geopolitics-bot)"
    ),
    "Accept": "application/rss+xml, application/xml, application/json, text/xml, */*",
}

HTML_TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")


@dataclass
class NewsItem:
    id: str
    title: str
    summary: str
    url: str
    source: str
    category: str
    published_at: datetime
    priority: int = 2
    engagement: int = 0  # Reddit upvotes / CryptoPanic votes if available


def clean_text(raw: str | None, max_len: int = 350) -> str:
    """Remove HTML tags, unescape entities, and normalize whitespace."""
    if not raw:
        return ""
    text = HTML_TAG_RE.sub(" ", raw)
    text = html.unescape(text)
    text = WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def _parse_entry_date(entry: dict) -> Optional[datetime]:
    for attr in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed_time = entry.get(attr)
        if parsed_time:
            try:
                ts = calendar.timegm(parsed_time)
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            except (TypeError, ValueError, OverflowError):
                continue
    return None


def _parse_xml_fallback(content: bytes) -> List[dict]:
    """Minimal stdlib RSS/Atom parser used only if feedparser is not installed."""
    entries: List[dict] = []
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return entries

    # RSS 2.0 <item>
    for item in root.findall(".//item")[:20]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        summary = (item.findtext("description") or "").strip()
        pub_raw = (item.findtext("pubDate") or "").strip()
        parsed_dt = None
        if pub_raw:
            try:
                parsed_dt = email.utils.parsedate_to_datetime(pub_raw)
            except (TypeError, ValueError):
                parsed_dt = None
        entries.append(
            {
                "title": title,
                "link": link,
                "summary": summary,
                "_dt": parsed_dt,
            }
        )
    return entries


def fetch_rss_source(source: FeedSource, timeout: int = 12) -> List[NewsItem]:
    """Download and parse a single RSS/Atom feed."""
    items: List[NewsItem] = []
    try:
        resp = requests.get(source.url, headers=DEFAULT_HEADERS, timeout=timeout)
        resp.raise_for_status()
        if feedparser is not None:
            entries = feedparser.parse(resp.content).entries[:20]
        else:
            entries = _parse_xml_fallback(resp.content)
    except Exception as exc:
        logger.warning("RSS source failed [%s]: %s", source.name, exc)
        return items

    now = datetime.now(timezone.utc)
    for entry in entries:
        title = clean_text(entry.get("title", ""), max_len=240)
        url = normalize_url(entry.get("link", ""))
        if not title or not url:
            continue

        # У Google News в конце заголовка часто дублируется имя источника ("... - Reuters")
        display_source = source.name
        if source.name.startswith("Google News") and " - " in title:
            parts = title.rsplit(" - ", 1)
            if len(parts[1]) <= 40:
                title, display_source = parts[0].strip(), parts[1].strip()

        summary = clean_text(
            entry.get("summary") or entry.get("description") or "",
            max_len=320,
        )
        # Google News в description часто просто повторяет заголовок + имя источника
        if summary.lower().startswith(title.lower()[:60]):
            summary = ""
        published_at = entry.get("_dt") or _parse_entry_date(entry) or now
        if published_at.tzinfo is None:
            published_at = published_at.replace(tzinfo=timezone.utc)

        items.append(
            NewsItem(
                id=make_item_id(url, title),
                title=title,
                summary=summary,
                url=url,
                source=display_source,
                category=source.category,
                published_at=published_at,
                priority=source.priority,
            )
        )
    return items


def fetch_reddit_subreddit(subreddit: str, category: str, timeout: int = 12) -> List[NewsItem]:
    """Fetch top/hot recent posts from a subreddit via RSS (with JSON fallback)."""
    items: List[NewsItem] = []
    headers = {
        "User-Agent": "python:crypto-geopolitics-digest:v1.0 (automated news monitor)",
    }

    # 1. Пробуем JSON API (даёт счётчик апвоутов для оценки важности)
    json_url = f"https://www.reddit.com/r/{subreddit}/hot.json?limit=15"
    try:
        resp = requests.get(json_url, headers=headers, timeout=timeout)
        if resp.status_code == 200:
            data = resp.json()
            for child in data.get("data", {}).get("children", []):
                post = child.get("data", {})
                if post.get("stickied") or post.get("over_18"):
                    continue
                score = int(post.get("score", 0) or 0)
                if score < 30:
                    continue
                title = clean_text(post.get("title", ""), max_len=240)
                permalink = post.get("permalink", "")
                external_url = post.get("url", "")
                url = normalize_url(
                    external_url if external_url.startswith("http") and "reddit.com" not in external_url
                    else f"https://www.reddit.com{permalink}"
                )
                created_utc = post.get("created_utc")
                published_at = (
                    datetime.fromtimestamp(float(created_utc), tz=timezone.utc)
                    if created_utc
                    else datetime.now(timezone.utc)
                )
                summary = clean_text(post.get("selftext", ""), max_len=250)
                items.append(
                    NewsItem(
                        id=make_item_id(url, title),
                        title=title,
                        summary=summary or f"Reddit r/{subreddit} ({score} upvotes)",
                        url=url,
                        source=f"Reddit r/{subreddit}",
                        category=category,
                        published_at=published_at,
                        priority=2,
                        engagement=score,
                    )
                )
            return items
    except Exception as exc:
        logger.debug("Reddit JSON failed for r/%s: %s", subreddit, exc)

    # 2. Фоллбек на RSS-ленту Reddit
    rss_source = FeedSource(
        name=f"Reddit r/{subreddit}",
        url=f"https://www.reddit.com/r/{subreddit}/hot.rss?limit=10",
        category=category,
        priority=2,
    )
    return fetch_rss_source(rss_source, timeout=timeout)


def fetch_cryptopanic(api_key: str, timeout: int = 12) -> List[NewsItem]:
    """Fetch breaking crypto & X/Twitter-aggregated news from CryptoPanic API."""
    if not api_key:
        return []
    items: List[NewsItem] = []
    url = "https://cryptopanic.com/api/v1/posts/"
    params = {
        "auth_token": api_key,
        "public": "true",
        "kind": "news",
        "filter": "important",
    }
    try:
        resp = requests.get(url, params=params, headers=DEFAULT_HEADERS, timeout=timeout)
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        logger.warning("CryptoPanic API failed: %s", exc)
        return items

    for post in payload.get("results", [])[:25]:
        title = clean_text(post.get("title", ""), max_len=240)
        link = normalize_url(post.get("url", ""))
        if not title or not link:
            continue
        published_str = post.get("published_at")
        try:
            published_at = datetime.fromisoformat(published_str.replace("Z", "+00:00"))
        except Exception:
            published_at = datetime.now(timezone.utc)

        source_title = (post.get("source") or {}).get("title") or "CryptoPanic"
        votes = post.get("votes") or {}
        engagement = int(votes.get("important", 0) or 0) + int(votes.get("positive", 0) or 0) + int(
            votes.get("negative", 0) or 0
        )
        currencies = [c.get("code", "") for c in (post.get("currencies") or []) if c.get("code")]
        summary = f"Тикеры: {', '.join(currencies)}" if currencies else ""

        items.append(
            NewsItem(
                id=make_item_id(link, title),
                title=title,
                summary=summary,
                url=link,
                source=f"{source_title} (CryptoPanic)",
                category="crypto",
                published_at=published_at,
                priority=1,
                engagement=engagement,
            )
        )
    return items


def deduplicate_batch(items: List[NewsItem]) -> List[NewsItem]:
    """Deduplicate items within a single fetched batch by ID and title similarity."""
    # Сортируем: сначала более приоритетные, затем более свежие
    ordered = sorted(
        items,
        key=lambda x: (x.priority, -x.engagement, -x.published_at.timestamp()),
    )
    unique: List[NewsItem] = []
    seen_ids: set[str] = set()
    seen_token_sets: List[set[str]] = []

    for item in ordered:
        if item.id in seen_ids:
            continue
        tokens = title_tokens(item.title)
        if len(tokens) >= 4 and any(is_similar_title(tokens, prev, threshold=0.6) for prev in seen_token_sets):
            continue
        seen_ids.add(item.id)
        if tokens:
            seen_token_sets.append(tokens)
        unique.append(item)

    return unique


def fetch_all_news(settings: Settings) -> List[NewsItem]:
    """Concurrently fetch news from all enabled sources and filter by freshness."""
    all_rss = list(DEFAULT_RSS_SOURCES) + list(settings.extra_rss_feeds)
    collected: List[NewsItem] = []

    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = []
        for src in all_rss:
            futures.append(executor.submit(fetch_rss_source, src, settings.request_timeout))
        for sub, cat in REDDIT_SUBREDDITS:
            futures.append(executor.submit(fetch_reddit_subreddit, sub, cat, settings.request_timeout))
        if settings.cryptopanic_api_key:
            futures.append(executor.submit(fetch_cryptopanic, settings.cryptopanic_api_key, settings.request_timeout))

        for future in as_completed(futures):
            try:
                collected.extend(future.result())
            except Exception as exc:
                logger.warning("Unexpected error in fetcher worker: %s", exc)

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=settings.max_news_age_hours)

    fresh_items = [
        item for item in collected
        if item.published_at >= cutoff and item.published_at <= now + timedelta(minutes=15)
    ]

    deduped = deduplicate_batch(fresh_items)
    logger.info(
        "Fetched %d raw items -> %d fresh (last %.1fh) -> %d unique",
        len(collected),
        len(fresh_items),
        settings.max_news_age_hours,
        len(deduped),
    )
    return deduped
