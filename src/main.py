"""Entrypoint for the Crypto & Geopolitics Telegram News Bot."""

from __future__ import annotations

import argparse
import logging
import sys

from src.analyzer import analyze_news
from src.config import load_settings
from src.fetcher import fetch_all_news
from src.storage import SeenStorage
from src.telegram_sender import format_digest_messages, send_telegram_messages

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("news_bot")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Crypto & Geopolitics Telegram News Digest Bot"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Собрать и проанализировать новости, вывести дайджест в консоль без отправки в Telegram и без сохранения состояния.",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Не обновлять data/seen_news.json.",
    )
    parser.add_argument(
        "--max-age-hours",
        type=float,
        default=None,
        help="Переопределить максимальный возраст новостей в часах.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    settings = load_settings()

    if args.max_age_hours is not None:
        settings.max_news_age_hours = max(0.5, args.max_age_hours)

    storage = SeenStorage(retention_days=settings.seen_retention_days)

    logger.info("Fetching news from all configured sources...")
    fetched = fetch_all_news(settings)

    unseen = [item for item in fetched if not storage.is_seen(item.id, item.title)]
    logger.info("Unseen fresh items to evaluate: %d", len(unseen))

    if not unseen:
        logger.info("No new articles since last run. Nothing to send.")
        return 0

    digest = analyze_news(unseen, settings)

    if not digest.items:
        logger.info("No high-impact news found in this cycle. Staying quiet.")
        if not args.dry_run and not args.no_save:
            storage.mark_seen([(item.id, item.title) for item in unseen[: settings.max_candidates_for_ai]])
            storage.save()
        return 0

    daily_number = storage.next_daily_number(timezone_offset=settings.timezone_offset)
    messages = format_digest_messages(
        digest,
        timezone_offset=settings.timezone_offset,
        daily_number=daily_number,
    )

    if args.dry_run:
        logger.info("DRY RUN — Telegram messages (%d):", len(messages))
        for i, msg in enumerate(messages, start=1):
            print(f"\n{'=' * 20} MESSAGE {i}/{len(messages)} {'=' * 20}")
            print(msg)
            print("=" * 55)
        return 0

    ok = send_telegram_messages(messages, settings)
    if not ok:
        logger.error("Failed to deliver digest to Telegram. State will NOT be updated.")
        return 1

    logger.info("Successfully delivered digest #%d (%d items, %d message(s)).", daily_number, len(digest.items), len(messages))

    if not args.no_save:
        storage.record_daily_send(timezone_offset=settings.timezone_offset)
        storage.mark_seen([(item.id, item.title) for item in unseen[: settings.max_candidates_for_ai]])
        storage.save()

    return 0


if __name__ == "__main__":
    sys.exit(main())
