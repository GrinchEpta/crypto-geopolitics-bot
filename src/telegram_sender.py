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

CATEGORY_LABELS = {
    "geopolitics": "Геополитика",
    "macro": "Макро",
    "crypto": "Крипта",
    "memecoins": "Мемкоины",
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


def _format_item_block(item: AnalyzedNews, index: int = 1, timezone_offset: int = 5) -> str:
    cat_label = CATEGORY_LABELS.get(item.category, "Крипта")
    title = html.escape(item.title_ru)
    summary = html.escape(item.summary_ru)
    source = html.escape(item.source)
    url = _safe_url(item.url)
    pub_time = _format_published_time(item.published_at, timezone_offset)

    lines = [f"<b>{index}. {title}</b>"]
    if summary:
        lines.append(summary)

    if item.coin_impacts:
        for ci in item.coin_impacts:
            coin_name = html.escape(ci.coin)
            dir_badge = COIN_DIRECTION_BADGES.get(ci.direction, "🟡 Волатильно")
            if ci.reason_ru:
                reason = html.escape(ci.reason_ru)
                lines.append(f"<b>{coin_name}</b> · {dir_badge} — {reason}")
            else:
                lines.append(f"<b>{coin_name}</b> · {dir_badge}")

    meta_parts = [cat_label]
    if pub_time:
        meta_parts.append(pub_time)
    if url:
        meta_parts.append(f'<a href="{url}">{source}</a>')
    else:
        meta_parts.append(source)
    lines.append(f"<i>{' · '.join(meta_parts)}</i>")

    return "\n".join(lines)


def format_digest_messages(
    digest: DigestResult,
    timezone_offset: int = 5,
    daily_number: int = 1,
) -> List[str]:
    """Build minimalist Telegram HTML messages with daily date and sequential number."""
    if not digest.items:
        return []

    tz = timezone(timedelta(hours=timezone_offset))
    now_local = datetime.now(tz)
    date_str = now_local.strftime("%d.%m.%Y")
    time_str = now_local.strftime("%H:%M")

    header = f"<b>{date_str}  ·  #{daily_number}</b>  <i>({time_str})</i>\n──────────"
    blocks = [
        _format_item_block(item, index=idx, timezone_offset=timezone_offset)
        for idx, item in enumerate(digest.items, start=1)
    ]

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
