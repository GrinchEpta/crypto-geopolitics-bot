"""Unit tests (compatible with both unittest and pytest)."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.analyzer import (
    AnalyzedNews,
    CoinImpact,
    DigestResult,
    _parse_ai_response,
    fallback_keyword_filter,
)
from src.config import Settings
from src.fetcher import NewsItem, clean_text, deduplicate_batch
from src.storage import SeenStorage, is_similar_title, make_item_id, normalize_url, title_tokens
from src.telegram_sender import TELEGRAM_MAX_LEN, _visible_len, format_digest_messages


def _sample_settings() -> Settings:
    return Settings(
        telegram_bot_token="123:test",
        telegram_chat_id="999",
        telegram_topic_id=None,
        gemini_api_key="",
        gemini_model="gemini-2.5-flash",
        cryptopanic_api_key="",
        extra_rss_feeds=[],
        min_importance=6,
        max_news_per_digest=5,
        max_news_age_hours=3.0,
        timezone_offset=3,
    )


def _make_news(
    url: str,
    title: str,
    summary: str = "",
    source: str = "Reuters",
    category: str = "geopolitics",
    priority: int = 1,
) -> NewsItem:
    return NewsItem(
        id=make_item_id(url, title),
        title=title,
        summary=summary,
        url=url,
        source=source,
        category=category,
        published_at=datetime.now(timezone.utc),
        priority=priority,
    )


class TestNewsBot(unittest.TestCase):
    def test_normalize_url_strips_tracking_params(self) -> None:
        u1 = "https://example.com/news/btc/?utm_source=twitter&utm_medium=social#top"
        u2 = "https://example.com/news/btc"
        self.assertEqual(normalize_url(u1), normalize_url(u2))
        self.assertEqual(make_item_id(u1, "BTC"), make_item_id(u2, "BTC"))

    def test_title_similarity_catches_duplicates(self) -> None:
        t1 = title_tokens("Federal Reserve holds interest rates steady amid sticky inflation")
        t2 = title_tokens("Federal Reserve holds interest rates steady amid inflation concerns")
        t3 = title_tokens("Ethereum layer 2 network launches major upgrade")
        self.assertTrue(is_similar_title(t1, t2, threshold=0.6))
        self.assertFalse(is_similar_title(t1, t3, threshold=0.6))

    def test_seen_storage_persists_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_file = Path(tmp_dir) / "seen.json"
            storage = SeenStorage(path=db_file, retention_days=7)
            item = _make_news(
                "https://coindesk.com/sec-etf",
                "SEC approves new spot Bitcoin and Ethereum ETF options trading",
            )
            self.assertFalse(storage.is_seen(item.id, item.title))

            storage.mark_seen([(item.id, item.title)])
            storage.save()

            reloaded = SeenStorage(path=db_file, retention_days=7)
            self.assertTrue(reloaded.is_seen(item.id, item.title))
            # Near-duplicate headline from another site should also be caught
            self.assertTrue(
                reloaded.is_seen(
                    "different_id_123",
                    "SEC approves new spot Bitcoin Ethereum ETF options trading today",
                )
            )

    def test_daily_message_counter_increments_and_resets_on_new_day(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_file = Path(tmp_dir) / "seen.json"
            storage = SeenStorage(path=db_file, retention_days=7)
            self.assertEqual(storage.next_daily_number(timezone_offset=5), 1)
            storage.record_daily_send(timezone_offset=5)
            storage.save()

            reloaded = SeenStorage(path=db_file, retention_days=7)
            self.assertEqual(reloaded.next_daily_number(timezone_offset=5), 2)
            reloaded.record_daily_send(timezone_offset=5)
            self.assertEqual(reloaded.next_daily_number(timezone_offset=5), 3)

            # Simulate previous day stored -> should reset to 1
            reloaded.daily_date = "2020-01-01"
            self.assertEqual(reloaded.next_daily_number(timezone_offset=5), 1)

    def test_deduplicate_batch_keeps_higher_priority(self) -> None:
        a = _make_news(
            "https://site-a.com/1",
            "US announces new trade tariffs on Chinese semiconductor imports",
            source="Site A",
            priority=2,
        )
        b = _make_news(
            "https://site-b.com/2",
            "US announces new trade tariffs on Chinese semiconductor imports today",
            source="Reuters",
            priority=1,
        )
        unique = deduplicate_batch([a, b])
        self.assertEqual(len(unique), 1)
        self.assertEqual(unique[0].source, "Reuters")

    def test_clean_text_removes_html(self) -> None:
        raw = "<p>Bitcoin &amp; <b>Ethereum</b> rally &nbsp; sharply</p>"
        self.assertEqual(clean_text(raw), "Bitcoin & Ethereum rally sharply")

    def test_parse_ai_response_matches_original_urls_and_filters_importance(self) -> None:
        settings = _sample_settings()
        n1 = _make_news("https://reuters.com/fed-rate", "Fed signals potential rate cut")
        n2 = _make_news("https://spam.com/minor", "Minor altcoin logo update")
        candidates = {n1.id: n1, n2.id: n2}

        fake_json = json.dumps(
            {
                "market_mood_ru": "Умеренно позитивный фон на ожиданиях смягчения политики ФРС.",
                "items": [
                    {
                        "id": n1.id,
                        "category": "macro",
                        "importance": 9,
                        "sentiment": "bullish",
                        "title_ru": "ФРС намекнула на снижение ставки",
                        "summary_ru": "Руководство ФРС допустило смягчение ДКП при замедлении инфляции.",
                        "crypto_impact_ru": "Рост ликвидности традиционно поддерживает BTC и альткоины.",
                        "coin_impacts": [
                            {"coin": "BTC", "direction": "positive", "reason_ru": "приток ликвидности"},
                            {"coin": "DOGE / Мемкоины", "direction": "positive", "reason_ru": "рост аппетита к риску"},
                        ],
                    },
                    {
                        "id": n2.id,
                        "category": "crypto",
                        "importance": 3,
                        "sentiment": "neutral",
                        "title_ru": "Мелкая новость",
                        "summary_ru": "Незначительное событие.",
                        "crypto_impact_ru": "Нет влияния.",
                    },
                    {
                        "id": "hallucinated_id",
                        "category": "crypto",
                        "importance": 10,
                        "sentiment": "bullish",
                        "title_ru": "Фейк",
                        "summary_ru": "Не должно попасть в выдачу.",
                        "crypto_impact_ru": "Нет.",
                    },
                ],
            },
            ensure_ascii=False,
        )

        digest = _parse_ai_response(f"```json\n{fake_json}\n```", candidates, settings)
        self.assertTrue(digest.used_ai)
        self.assertEqual(len(digest.items), 1)
        self.assertEqual(digest.items[0].url, "https://reuters.com/fed-rate")
        self.assertEqual(digest.items[0].importance, 9)
        self.assertEqual(len(digest.items[0].coin_impacts), 2)
        self.assertEqual(digest.items[0].coin_impacts[1].coin, "DOGE / Мемкоины")
        self.assertEqual(digest.items[0].coin_impacts[1].direction, "positive")

    def test_fallback_keyword_filter_drops_noise_and_keeps_catalysts(self) -> None:
        settings = _sample_settings()
        good = _make_news(
            "https://cnbc.com/fed",
            "Federal Reserve warns on inflation and interest rate trajectory amid new tariffs",
            category="macro",
            priority=1,
        )
        noise = _make_news(
            "https://clickbait.com/pred",
            "Bitcoin price prediction: Top 5 altcoins that could hit 100x in presale",
            category="crypto",
            priority=2,
        )
        digest = fallback_keyword_filter([good, noise], settings, reason="test", translate=False)
        self.assertFalse(digest.used_ai)
        self.assertEqual(len(digest.items), 1)
        self.assertEqual(digest.items[0].id, good.id)
        self.assertNotIn("AI-анализ", digest.items[0].crypto_impact_ru)

    def test_format_digest_escapes_html_and_splits_long_messages(self) -> None:
        pub_utc = datetime(2026, 12, 6, 14, 15, tzinfo=timezone.utc)
        items = [
            AnalyzedNews(
                id=f"id_{i}",
                category="geopolitics" if i % 2 == 0 else "crypto",
                importance=8,
                sentiment="volatile",
                title_ru=f"Заголовок #{i} <script> & тест",
                summary_ru="Подробное описание события " * 25,
                crypto_impact_ru="Ожидается повышенная волатильность BTC > $100k.",
                source="Reuters & Bloomberg",
                url=f"https://example.com/news/{i}?a=1&b=2",
                published_at=pub_utc,
                coin_impacts=[
                    CoinImpact(coin="BTC", direction="negative", reason_ru="уход от риска"),
                    CoinImpact(coin="PEPE", direction="positive", reason_ru="листинг на бирже"),
                ],
            )
            for i in range(10)
        ]
        digest = DigestResult(
            market_mood_ru="Рынок в режиме ожидания <ключевых> данных.",
            items=items,
            used_ai=True,
        )
        messages = format_digest_messages(digest, timezone_offset=5, daily_number=2)
        self.assertGreaterEqual(len(messages), 2)
        for msg in messages:
            self.assertLessEqual(_visible_len(msg), TELEGRAM_MAX_LEN)
            self.assertNotIn("<script>", msg)
            self.assertIn("&lt;script&gt;", msg)
            self.assertNotIn("Дайджест", msg)
            self.assertNotIn("без AI", msg)
        # Daily header with #2, numbered headlines, official publication time (14:15 UTC -> 19:15 UTC+5)
        self.assertIn("#2</b>", messages[0])
        self.assertIn("<b>1. Заголовок #0", messages[0])
        self.assertIn("<b>2. Заголовок #1", messages[0])
        self.assertIn("06.12 19:15", messages[0])
        self.assertIn("🔴 Отрицательно", messages[0])
        self.assertIn("🟢 Положительно", messages[0])

        # Also confirm no "без AI" / "Дайджест" banner when used_ai=False
        non_ai_msgs = format_digest_messages(
            DigestResult(market_mood_ru="", items=items[:1], used_ai=False),
            timezone_offset=5,
            daily_number=1,
        )
        self.assertIn("#1</b>", non_ai_msgs[0])
        self.assertNotIn("Дайджест", non_ai_msgs[0])
        self.assertNotIn("без AI", non_ai_msgs[0])


if __name__ == "__main__":
    unittest.main()
