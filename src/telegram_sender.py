"""Telegram HTML digest formatting and Bot API delivery."""

from __future__ import annotations

import html
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import List

import requests

from src.analyzer import AnalyzedNews, DigestResult
from src.config import Settings

logger = logging.getLogger(__name__)

TELEGRAM_MAX_LEN = 4000
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _visible_len(html_text: str) -> int:
    """Telegram counts the 4096-char limit on visible text after HTML entity parsing."""
    return len(html.unescape(_HTML_TAG_RE.sub("", html_text)))

CATEGORY_BADGES = {
    "geopolitics": ("🌍", "ГЕОПОЛИТИКА"),
    "macro": ("🏛", "МАКРО"),
    "crypto": ("🪙", "КРИПТА"),
    "memecoins": ("🐸", "МЕМКОИНЫ / АЛЬТЫ"),
}

SENTIMENT_BADGES = {
    "bullish": "📈 Положительно",
    "bearish": "📉 Отрицательно",
    "volatile": "⚡ Волатильно",
    "neutral": "⚖️ Нейтрально",
}

COIN_DIRECTION_BADGES = {
    "positive": "🟢 Положительно",
    "negative": "🔴 Отрицательно",
    "mixed": "🟡 Волатильно",
}


def _safe_url(url: str) -> str:
    clean = (url or "").strip()
    if clean.startswith(("http://", "https://")):
        return html.escape(clean, quote=True)
    return ""


def _format_published_time(published_at: datetime | None, timezone_offset: int) -> str:
    if published_at is None:
        return ""
    dt = published_at
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    tz = timezone(timedelta(hours=timezone_offset))
    local_dt = dt.astimezone(tz)
    return local_dt.strftime("%d.%m %H:%M")


def _format_item_block(item: AnalyzedNews, timezone_offset: int = 5) -> str:
    cat_icon, cat_label = CATEGORY_BADGES.get(item.category, ("📰", "НОВОСТИ"))
    sentiment_label = SENTIMENT_BADGES.get(item.sentiment, "⚖️ Нейтральный")
    fire = "🔥 " if item.importance >= 8 else ""

    title = html.escape(item.title_ru)
    summary = html.escape(item.summary_ru)
    impact = html.escape(item.crypto_impact_ru)
    source = html.escape(item.source)
    url = _safe_url(item.url)
    pub_time = _format_published_time(item.published_at, timezone_offset)
    time_suffix = f"  •  🕒 {pub_time}" if pub_time else ""

    lines = [f"{fire}{cat_icon} <b>[{cat_label}] {title}</b>{time_suffix}"]
    if summary:
        lines.append(summary)
    if impact:
        lines.append(f"💡 <i>Крипта ({sentiment_label}):</i> {impact}")
    else:
        lines.append(f"💡 <i>Фон для крипты:</i> {sentiment_label}")

    if url:
        lines.append(f'🔗 <a href="{url}">{source}</a>  •  Важность: {item.importance}/10')
    else:
        lines.append(f"🔗 {source}  •  Важность: {item.importance}/10")

    if item.coin_impacts:
        lines.append("🎯 <b>Влияние на монеты:</b>")
        for ci in item.coin_impacts:
            coin_name = html.escape(ci.coin)
            dir_badge = COIN_DIRECTION_BADGES.get(ci.direction, "🟡 Волатильно")
            if ci.reason_ru:
                reason = html.escape(ci.reason_ru)
                lines.append(f"  • <b>{coin_name}</b> — {dir_badge} ({reason})")
            else:
                lines.append(f"  • <b>{coin_name}</b> — {dir_badge}")

    return "\n".join(lines)


def format_digest_messages(digest: DigestResult, timezone_offset: int = 5) -> List[str]:
    """Build one or more Telegram HTML messages within the 4096-character limit."""
    if not digest.items:
        return []

    tz = timezone(timedelta(hours=timezone_offset))
    now_local = datetime.now(tz)
    sign = "+" if timezone_offset >= 0 else ""
    tz_label = f"UTC{sign}{timezone_offset}"

    header_lines = [
        f"🌐 <b>Дайджест: Геополитика и Крипторынок</b>",
        f"🕒 {now_local.strftime('%d.%m.%Y %H:%M')} ({tz_label})  •  Важных новостей: {len(digest.items)}",
    ]
    if digest.market_mood_ru:
        header_lines.append(f"\n📊 <b>Общий фон:</b> {html.escape(digest.market_mood_ru)}")
    if not digest.used_ai:
        header_lines.append("\n⚠️ <i>Режим без AI-перевода (фильтр по ключевым словам)</i>")

    header = "\n".join(header_lines)
    blocks = [_format_item_block(item, timezone_offset=timezone_offset) for item in digest.items]

    messages: List[str] = []
    current = header

    for block in blocks:
        candidate = f"{current}\n\n{block}"
        if _visible_len(candidate) <= TELEGRAM_MAX_LEN:
            current = candidate
        else:
            messages.append(current)
            current = block

    if current:
        messages.append(current)

    return messages


def send_telegram_messages(messages: List[str], settings: Settings) -> bool:
    """Send formatted HTML messages via Telegram Bot API with retry logic."""
    if not messages:
        return True
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        raise ValueError("TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID обязательны для отправки.")

    endpoint = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"

    for idx, text in enumerate(messages, start=1):
        payload: dict = {
            "chat_id": settings.telegram_chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if settings.telegram_topic_id is not None:
            payload["message_thread_id"] = settings.telegram_topic_id

        sent = False
        for attempt in range(1, 4):
            try:
                resp = requests.post(endpoint, json=payload, timeout=15)
                if resp.status_code == 200:
                    sent = True
                    break
                if resp.status_code == 429:
                    retry_after = int(resp.json().get("parameters", {}).get("retry_after", 5))
                    logger.warning("Telegram rate limit (429), sleeping %ds...", retry_after)
                    time.sleep(min(retry_after, 30))
                    continue
                logger.error(
                    "Telegram API error (attempt %d/3, part %d/%d): HTTP %d — %s",
                    attempt,
                    idx,
                    len(messages),
                    resp.status_code,
                    resp.text[:300],
                )
            except requests.RequestException as exc:
                logger.error("Telegram network error (attempt %d/3): %s", attempt, exc)
            time.sleep(2 * attempt)

        if not sent:
            return False

        if idx < len(messages):
            time.sleep(0.5)

    return True
