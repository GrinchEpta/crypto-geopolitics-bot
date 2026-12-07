"""Configuration, news sources, and runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import List

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv() -> bool:
        env_path = Path(__file__).resolve().parent.parent / ".env"
        if not env_path.exists():
            return False
        for line in env_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, val = stripped.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
        return True

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
SEEN_FILE = DATA_DIR / "seen_news.json"


@dataclass(frozen=True)
class FeedSource:
    name: str
    url: str
    category: str  # "crypto", "geopolitics", "macro", "reddit", "x_bridge"
    priority: int = 2  # 1 = highest, 3 = lower


# Основные RSS-источники (работают бесплатно и без API-ключей)
DEFAULT_RSS_SOURCES: List[FeedSource] = [
    # --- Крипторынок, альткоины и мемкоины ---
    FeedSource("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "crypto", priority=1),
    FeedSource("Cointelegraph", "https://cointelegraph.com/rss", "crypto", priority=1),
    FeedSource("The Block", "https://www.theblock.co/rss.xml", "crypto", priority=1),
    FeedSource("Decrypt", "https://decrypt.co/feed", "crypto", priority=2),
    FeedSource("CryptoSlate", "https://cryptoslate.com/feed/", "crypto", priority=2),
    FeedSource("Watcher.Guru", "https://watcher.guru/news/feed", "crypto", priority=1),
    FeedSource("BeInCrypto", "https://beincrypto.com/feed/", "memecoins", priority=2),
    FeedSource("U.Today", "https://u.today/rss", "memecoins", priority=2),
    # --- Геополитика и мировая экономика ---
    FeedSource("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml", "geopolitics", priority=1),
    FeedSource("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "geopolitics", priority=2),
    FeedSource(
        "CNBC World",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362",
        "geopolitics",
        priority=1,
    ),
    FeedSource(
        "CNBC Economy",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
        "macro",
        priority=1,
    ),
    FeedSource(
        "MarketWatch Top",
        "https://feeds.content.dowjones.io/public/rss/mw_topstories",
        "macro",
        priority=2,
    ),
    # --- Google News агрегаторы (подтягивают Reuters, Bloomberg, FT, WSJ, AP и X-инфоповоды) ---
    FeedSource(
        "Google News: Geopolitics & Macro",
        (
            "https://news.google.com/rss/search?"
            "q=(geopolitics+OR+sanctions+OR+tariffs+OR+%22Federal+Reserve%22+OR+inflation+OR+OPEC+OR+conflict)"
            "+when:6h&hl=en-US&gl=US&ceid=US:en"
        ),
        "geopolitics",
        priority=1,
    ),
    FeedSource(
        "Google News: Crypto Catalysts",
        (
            "https://news.google.com/rss/search?"
            "q=(Bitcoin+OR+Ethereum+OR+Solana+OR+XRP+OR+crypto+OR+SEC+OR+%22crypto+ETF%22+OR+stablecoin+OR+Binance+OR+Coinbase)"
            "+when:6h&hl=en-US&gl=US&ceid=US:en"
        ),
        "crypto",
        priority=1,
    ),
    FeedSource(
        "Google News: Memecoins & Altcoins",
        (
            "https://news.google.com/rss/search?"
            "q=(memecoin+OR+%22meme+coin%22+OR+Dogecoin+OR+DOGE+OR+PEPE+OR+SHIB+OR+BONK+OR+WIF+OR+FLOKI+OR+%22Binance+listing%22+OR+%22Coinbase+listing%22+OR+altcoin)"
            "+when:6h&hl=en-US&gl=US&ceid=US:en"
        ),
        "memecoins",
        priority=1,
    ),
]

# Сабреддиты для мониторинга обсуждений и срочных новостей
REDDIT_SUBREDDITS: List[tuple[str, str]] = [
    ("CryptoCurrency", "crypto"),
    ("Bitcoin", "crypto"),
    ("solana", "memecoins"),
    ("memecoins", "memecoins"),
    ("geopolitics", "geopolitics"),
    ("worldnews", "geopolitics"),
    ("Economics", "macro"),
]


@dataclass
class Settings:
    telegram_bot_token: str
    telegram_chat_id: str
    telegram_topic_id: int | None
    gemini_api_key: str
    gemini_model: str
    cryptopanic_api_key: str
    extra_rss_feeds: List[FeedSource]
    min_importance: int
    max_news_per_digest: int
    max_news_age_hours: float
    timezone_offset: int
    request_timeout: int = 12
    max_candidates_for_ai: int = 60
    seen_retention_days: int = 7


def _parse_int(value: str | None, default: int) -> int:
    if not value:
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _parse_float(value: str | None, default: float) -> float:
    if not value:
        return default
    try:
        return float(value.strip())
    except ValueError:
        return default


def _parse_optional_int(value: str | None) -> int | None:
    if not value or not value.strip():
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


def _parse_extra_feeds(raw: str | None) -> List[FeedSource]:
    if not raw:
        return []
    feeds: List[FeedSource] = []
    for idx, item in enumerate(raw.split(","), start=1):
        entry = item.strip()
        if not entry:
            continue
        # Поддерживаем формат "Название|URL" или просто "URL"
        if "|" in entry:
            name, url = entry.split("|", 1)
            feeds.append(FeedSource(name.strip() or f"Custom #{idx}", url.strip(), "x_bridge", priority=1))
        else:
            feeds.append(FeedSource(f"X/Custom #{idx}", entry, "x_bridge", priority=1))
    return feeds


def load_settings() -> Settings:
    return Settings(
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
        telegram_topic_id=_parse_optional_int(os.getenv("TELEGRAM_TOPIC_ID")),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
        cryptopanic_api_key=os.getenv("CRYPTOPANIC_API_KEY", "").strip(),
        extra_rss_feeds=_parse_extra_feeds(os.getenv("EXTRA_RSS_FEEDS")),
        min_importance=max(1, min(10, _parse_int(os.getenv("MIN_IMPORTANCE"), 6))),
        max_news_per_digest=max(1, min(15, _parse_int(os.getenv("MAX_NEWS_PER_DIGEST"), 7))),
        max_news_age_hours=max(0.5, _parse_float(os.getenv("MAX_NEWS_AGE_HOURS"), 3.0)),
        timezone_offset=_parse_int(os.getenv("TIMEZONE_OFFSET"), 5),
    )
