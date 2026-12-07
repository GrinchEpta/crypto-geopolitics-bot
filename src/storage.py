"""Deduplication and seen-news persistence."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Set
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from src.config import SEEN_FILE

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "fbclid",
    "gclid",
    "oc",
    "rss",
}

STOPWORDS = {
    "the", "a", "an", "to", "of", "in", "on", "for", "and", "or", "is", "are",
    "was", "were", "be", "by", "at", "as", "with", "from", "that", "this", "it",
    "its", "after", "over", "into", "amid", "says", "report", "news", "update",
}


def normalize_url(url: str) -> str:
    """Strip tracking parameters, fragments, and trailing slashes."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    clean_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    normalized = parsed._replace(
        scheme=parsed.scheme.lower() or "https",
        netloc=parsed.netloc.lower(),
        path=parsed.path.rstrip("/") or "/",
        query=urlencode(clean_query),
        fragment="",
    )
    return urlunparse(normalized)


def make_item_id(url: str, title: str) -> str:
    """Generate a stable deterministic hash for a news item."""
    norm_url = normalize_url(url)
    base = norm_url if norm_url else title.strip().lower()
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def title_tokens(title: str) -> Set[str]:
    """Extract normalized meaningful words from a headline for near-duplicate detection."""
    cleaned = re.sub(r"[^a-zA-Zа-яА-Я0-9\s]", " ", title.lower())
    return {w for w in cleaned.split() if len(w) > 2 and w not in STOPWORDS}


def is_similar_title(tokens_a: Set[str], tokens_b: Set[str], threshold: float = 0.6) -> bool:
    """Jaccard similarity check between two headline token sets."""
    if not tokens_a or not tokens_b:
        return False
    intersection = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    if union == 0:
        return False
    return (intersection / union) >= threshold


class SeenStorage:
    """Stores processed news IDs and titles in a JSON file."""

    def __init__(self, path: Path = SEEN_FILE, retention_days: int = 7) -> None:
        self.path = path
        self.retention_days = retention_days
        self.items: Dict[str, dict] = {}
        self.last_run: str | None = None
        self.daily_date: str | None = None
        self.daily_count: int = 0
        self._recent_token_sets: List[Set[str]] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.items = {}
            self.last_run = None
            self.daily_date = None
            self.daily_count = 0
            self._recent_token_sets = []
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = raw.get("items", {}) if isinstance(raw, dict) else {}
            self.last_run = raw.get("last_run") if isinstance(raw, dict) else None
            self.daily_date = raw.get("daily_date") if isinstance(raw, dict) else None
            self.daily_count = int(raw.get("daily_count", 0) or 0) if isinstance(raw, dict) else 0
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            self.items = {}
            self.last_run = None
            self.daily_date = None
            self.daily_count = 0
        self._prune()
        self._rebuild_token_index()

    def _prune(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days)
        kept: Dict[str, dict] = {}
        for item_id, meta in self.items.items():
            seen_at_str = meta.get("seen_at")
            try:
                seen_at = datetime.fromisoformat(seen_at_str)
                if seen_at.tzinfo is None:
                    seen_at = seen_at.replace(tzinfo=timezone.utc)
                if seen_at >= cutoff:
                    kept[item_id] = meta
            except (TypeError, ValueError):
                continue
        # Ограничиваем размер файла (храним максимум 1500 свежих записей)
        if len(kept) > 1500:
            sorted_entries = sorted(
                kept.items(),
                key=lambda kv: kv[1].get("seen_at", ""),
                reverse=True,
            )[:1500]
            kept = dict(sorted_entries)
        self.items = kept

    def _rebuild_token_index(self) -> None:
        self._recent_token_sets = [
            title_tokens(meta.get("title", ""))
            for meta in self.items.values()
            if meta.get("title")
        ]

    def is_seen(self, item_id: str, title: str) -> bool:
        if item_id in self.items:
            return True
        tokens = title_tokens(title)
        if len(tokens) >= 4:
            for existing_tokens in self._recent_token_sets:
                if is_similar_title(tokens, existing_tokens, threshold=0.65):
                    return True
        return False

    def mark_seen(self, entries: Iterable[tuple[str, str]]) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        for item_id, title in entries:
            self.items[item_id] = {
                "title": title[:200],
                "seen_at": now_iso,
            }
            tokens = title_tokens(title)
            if tokens:
                self._recent_token_sets.append(tokens)
        self.last_run = now_iso
        self._prune()

    def next_daily_number(self, timezone_offset: int = 5) -> int:
        """Return the sequential message number for today (resets to 1 each new local day)."""
        today = datetime.now(timezone(timedelta(hours=timezone_offset))).strftime("%Y-%m-%d")
        if self.daily_date == today:
            return self.daily_count + 1
        return 1

    def record_daily_send(self, timezone_offset: int = 5) -> int:
        """Increment and store today's sent message counter."""
        today = datetime.now(timezone(timedelta(hours=timezone_offset))).strftime("%Y-%m-%d")
        if self.daily_date == today:
            self.daily_count += 1
        else:
            self.daily_date = today
            self.daily_count = 1
        return self.daily_count

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "last_run": self.last_run or datetime.now(timezone.utc).isoformat(),
            "daily_date": self.daily_date,
            "daily_count": self.daily_count,
            "items": self.items,
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
