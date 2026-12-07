"""AI-powered news filtering, Russian summarization, and crypto impact scoring (with keyword fallback)."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

from src.config import Settings
from src.fetcher import NewsItem

logger = logging.getLogger(__name__)


@dataclass
class CoinImpact:
    coin: str  # Например: "BTC", "SOL", "DOGE", "PEPE", "Мемкоины"
    direction: str  # "positive" | "negative" | "mixed"
    reason_ru: str = ""


@dataclass
class AnalyzedNews:
    id: str
    category: str  # "geopolitics" | "macro" | "crypto" | "memecoins"
    importance: int  # 1..10
    sentiment: str  # "bullish" | "bearish" | "neutral" | "volatile"
    title_ru: str
    summary_ru: str
    crypto_impact_ru: str
    source: str
    url: str
    published_at: Optional[datetime] = None
    coin_impacts: List[CoinImpact] = field(default_factory=list)


@dataclass
class DigestResult:
    market_mood_ru: str = ""
    items: List[AnalyzedNews] = field(default_factory=list)
    used_ai: bool = True
    fallback_reason: str = ""


SYSTEM_PROMPT = """Ты — старший аналитик крипторынка (включая альткоины и мемкоины), макроэкономики и геополитики.
Твоя задача — из списка свежих заголовков отобрать ТОЛЬКО действительно важные новости, которые могут повлиять на криптовалютный рынок: как на крупные монеты (BTC, ETH, SOL, XRP, BNB, TON), так и на альткоины и мемкоины (DOGE, SHIB, PEPE, WIF, BONK, FLOKI, TRUMP, PENGU, AI/DeFi-токены и др.).

ЧТО ОТБИРАТЬ (importance 6-10):
1. Геополитика: обострение/деэскалация войн и конфликтов, крупные санкции, торговые пошлины/тарифы (США, Китай, ЕС), энергетические/нефтяные шоки (ОПЕК+), кризисы суверенных долгов, переломные заявления глав государств.
2. Макроэкономика: решения и заявления ФРС (Fed), ЕЦБ, Банка Японии, данные по инфляции (CPI/PPI), ВВП, безработице, доходностям облигаций США, ликвидности доллара (DXY).
3. Крипторынок (крупная капитализация): спотовые ETF (притоки/оттоки, заявки, одобрения), регуляция (SEC, CFTC, MiCA, законы), взломы/эксплойты, проблемы бирж/стейблкоинов (depeg), институциональные покупки/продажи, обновления сетей.
4. Мемкоины и альткоины (category: "memecoins"): листинги и делистинги на крупных биржах (Binance, Coinbase, Upbit, OKX, Bybit, Robinhood), крупные покупки/продажи китов, сжигания (burn) и крупные разлоки токенов (unlocks), громкие заявления Илона Маска / Трампа / Виталика / CZ, взрывной рост объёмов и громкие инфоповоды по мемкоинам (DOGE, SHIB, PEPE, BONK, WIF, FLOKI, Solana/Base/TON-мемкоины) и средне/малокапитализационным альтам.

ЧТО ИГНОРИРОВАТЬ (не включать в ответ):
- Явный спам и рекламу скам-пресейлов ("Топ-3 пресейла, которые дадут 1000x").
- Пустые гадания без новостей ("Аналитик предсказал цену на 2030 год").
- Локальные новости без влияния на мировые или крипторынки.
- Дубли одного и того же события (если 3 источника пишут об одном — выбери 1 лучший).

ТРЕБОВАНИЯ К ОТВЕТУ:
- Верни СТРОГО валидный JSON без лишнего текста.
- Все текстовые поля пиши на живом, грамотном русском языке, кратко и по делу.
- Используй ТОЛЬКО точные `id` из входного списка.
- Для КАЖДОЙ отобранной новости ОБЯЗАТЕЛЬНО заполни массив `coin_impacts` (от 1 до 4 элементов): укажи конкретные тикеры монет (например, `BTC`, `ETH`, `SOL`, `DOGE`, `PEPE`, `XRP`, `SHIB`, `WIF`, `BONK`, `TON`, или сектор вроде `Мемкоины (Solana)` / `Альткоины`), направление влияния (`positive` — положительно, `negative` — отрицательно; используй `mixed` только если эффект явно двоякий) и сверхкороткую причину (3-7 слов).
- Старайся балансировать дайджест: если есть важные новости и по геополитике/BTC, и по мемкоинам/альтам — включай оба типа.
- Если действительно важных новостей (importance >= min_importance) нет — верни пустой массив `items: []`.

Схема JSON:
{
  "market_mood_ru": "1 короткое предложение об общем новостном фоне (или пустая строка, если новостей нет)",
  "items": [
    {
      "id": "точный_id_из_входного_списка",
      "category": "geopolitics | macro | crypto | memecoins",
      "importance": 8,
      "sentiment": "bullish | bearish | neutral | volatile",
      "title_ru": "Краткий понятный заголовок на русском (до 95 символов)",
      "summary_ru": "Суть новости строго в 1 коротком предложении на русском (до 130 символов).",
      "crypto_impact_ru": "Короткое объяснение (1 предложение), как это влияет на крипторынок.",
      "coin_impacts": [
        {
          "coin": "BTC",
          "direction": "positive | negative | mixed",
          "reason_ru": "короткая причина (3-7 слов)"
        }
      ]
    }
  ]
}
"""

# Ключевые слова для резервного фильтра (если нет ключа Gemini или исчерпан лимит)
HIGH_IMPACT_KEYWORDS: Dict[str, tuple[int, str]] = {
    # Крипта и регуляторы
    "bitcoin": (3, "crypto"),
    "btc": (3, "crypto"),
    "ethereum": (2, "crypto"),
    "sec ": (3, "crypto"),
    "cftc": (3, "crypto"),
    "etf": (3, "crypto"),
    "stablecoin": (3, "crypto"),
    "usdt": (3, "crypto"),
    "tether": (3, "crypto"),
    "binance": (3, "crypto"),
    "coinbase": (2, "crypto"),
    "blackrock": (3, "crypto"),
    "hack": (3, "crypto"),
    "exploit": (3, "crypto"),
    "depeg": (4, "crypto"),
    "bankruptcy": (4, "crypto"),
    "liquidation": (3, "crypto"),
    # Мемкоины и альткоины
    "memecoin": (3, "memecoins"),
    "meme coin": (3, "memecoins"),
    "dogecoin": (3, "memecoins"),
    "doge": (3, "memecoins"),
    "shiba inu": (3, "memecoins"),
    "shib": (3, "memecoins"),
    "pepe": (3, "memecoins"),
    "bonk": (3, "memecoins"),
    "dogwifhat": (3, "memecoins"),
    "wif ": (3, "memecoins"),
    "floki": (3, "memecoins"),
    "solana": (3, "memecoins"),
    "xrp": (3, "crypto"),
    "toncoin": (3, "memecoins"),
    "listing": (3, "memecoins"),
    "delisting": (4, "memecoins"),
    "token unlock": (3, "memecoins"),
    "elon musk": (3, "memecoins"),
    # Макроэкономика
    "federal reserve": (4, "macro"),
    "fed ": (3, "macro"),
    "powell": (4, "macro"),
    "interest rate": (4, "macro"),
    "rate cut": (4, "macro"),
    "rate hike": (4, "macro"),
    "inflation": (3, "macro"),
    "cpi": (4, "macro"),
    "recession": (4, "macro"),
    "treasury": (3, "macro"),
    "dollar": (2, "macro"),
    "ecb": (3, "macro"),
    # Геополитика
    "sanctions": (4, "geopolitics"),
    "tariff": (4, "geopolitics"),
    "tariffs": (4, "geopolitics"),
    "trade war": (4, "geopolitics"),
    "missile": (3, "geopolitics"),
    "airstrike": (3, "geopolitics"),
    "ceasefire": (4, "geopolitics"),
    "invasion": (4, "geopolitics"),
    "nuclear": (4, "geopolitics"),
    "opec": (3, "geopolitics"),
    "oil ": (2, "geopolitics"),
    "nato": (3, "geopolitics"),
    "china": (2, "geopolitics"),
    "iran": (3, "geopolitics"),
    "israel": (3, "geopolitics"),
    "ukraine": (3, "geopolitics"),
    "russia": (3, "geopolitics"),
    "taiwan": (4, "geopolitics"),
    "trump": (2, "geopolitics"),
}

NOISE_PATTERNS = re.compile(
    r"(price prediction|could hit|top \d+ (?:altcoins|memecoins)|presale|best crypto to buy|"
    r"sponsored|giveaway|airdrop guide|how to buy)",
    re.IGNORECASE,
)

COIN_DETECT_RULES: List[tuple[str, str]] = [
    ("bitcoin", "BTC"),
    ("btc", "BTC"),
    ("ethereum", "ETH"),
    ("eth ", "ETH"),
    ("solana", "SOL"),
    ("sol ", "SOL"),
    ("xrp", "XRP"),
    ("dogecoin", "DOGE"),
    ("doge", "DOGE"),
    ("shiba", "SHIB"),
    ("shib", "SHIB"),
    ("pepe", "PEPE"),
    ("bonk", "BONK"),
    ("dogwifhat", "WIF"),
    ("floki", "FLOKI"),
    ("toncoin", "TON"),
    ("memecoin", "Мемкоины"),
    ("meme coin", "Мемкоины"),
    ("usdt", "USDT"),
    ("tether", "USDT"),
]

POSITIVE_WORDS = ("approve", "approval", "listing", "launch", "rate cut", "ceasefire", "surge", "rally", "inflow", "burn", "partnership", "adopt")
NEGATIVE_WORDS = ("hack", "exploit", "sanction", "tariff", "rate hike", "lawsuit", "delist", "depeg", "bankruptcy", "crash", "outflow", "war", "missile", "airstrike", "inflation")


def _extract_json_object(text: str) -> dict:
    """Safely extract JSON object from model output."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def _build_user_payload(candidates: List[NewsItem], settings: Settings) -> str:
    compact = [
        {
            "id": item.id,
            "source": item.source,
            "cat_hint": item.category,
            "title": item.title,
            "summary": item.summary[:220],
            "engagement": item.engagement,
        }
        for item in candidates
    ]
    return (
        f"Параметры: min_importance={settings.min_importance}, "
        f"max_items={settings.max_news_per_digest}.\n"
        f"Список свежих новостей ({len(compact)} шт.):\n"
        f"{json.dumps(compact, ensure_ascii=False)}"
    )


def _parse_ai_response(
    raw_text: str,
    candidates_by_id: Dict[str, NewsItem],
    settings: Settings,
) -> DigestResult:
    data = _extract_json_object(raw_text)
    mood = str(data.get("market_mood_ru", "") or "").strip()
    raw_items = data.get("items") or []

    analyzed: List[AnalyzedNews] = []
    seen_ids: set[str] = set()

    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        item_id = str(entry.get("id", "")).strip()
        original = candidates_by_id.get(item_id)
        if not original or item_id in seen_ids:
            continue

        try:
            importance = int(entry.get("importance", 0))
        except (TypeError, ValueError):
            importance = 0
        if importance < settings.min_importance:
            continue

        category = str(entry.get("category", original.category)).strip().lower()
        if category not in {"geopolitics", "macro", "crypto", "memecoins"}:
            category = (
                original.category
                if original.category in {"geopolitics", "macro", "crypto", "memecoins"}
                else "crypto"
            )

        sentiment = str(entry.get("sentiment", "neutral")).strip().lower()
        if sentiment not in {"bullish", "bearish", "neutral", "volatile"}:
            sentiment = "neutral"

        title_ru = str(entry.get("title_ru") or original.title).strip()
        summary_ru = str(entry.get("summary_ru") or "").strip()
        impact_ru = str(entry.get("crypto_impact_ru") or "").strip()

        raw_coin_impacts = entry.get("coin_impacts") or []
        coin_impacts: List[CoinImpact] = []
        if isinstance(raw_coin_impacts, list):
            for ci in raw_coin_impacts[:4]:
                if not isinstance(ci, dict):
                    continue
                coin = str(ci.get("coin", "")).strip()
                if not coin:
                    continue
                direction = str(ci.get("direction", "mixed")).strip().lower()
                if direction not in {"positive", "negative", "mixed"}:
                    if sentiment == "bullish":
                        direction = "positive"
                    elif sentiment == "bearish":
                        direction = "negative"
                    else:
                        direction = "mixed"
                reason_ru = str(ci.get("reason_ru", "")).strip()
                coin_impacts.append(
                    CoinImpact(coin=coin[:40], direction=direction, reason_ru=reason_ru[:120])
                )

        if not coin_impacts:
            fallback_dir = (
                "positive" if sentiment == "bullish"
                else "negative" if sentiment == "bearish"
                else "mixed"
            )
            coin_impacts.append(CoinImpact(coin="BTC / Крипторынок", direction=fallback_dir))

        seen_ids.add(item_id)
        analyzed.append(
            AnalyzedNews(
                id=item_id,
                category=category,
                importance=min(10, max(1, importance)),
                sentiment=sentiment,
                title_ru=title_ru,
                summary_ru=summary_ru,
                crypto_impact_ru=impact_ru,
                source=original.source,
                url=original.url,
                published_at=original.published_at,
                coin_impacts=coin_impacts,
            )
        )

    analyzed.sort(key=lambda x: x.importance, reverse=True)
    return DigestResult(
        market_mood_ru=mood,
        items=analyzed[: settings.max_news_per_digest],
        used_ai=True,
    )


def _infer_fallback_coin_impacts(haystack: str, category: str) -> tuple[str, List[CoinImpact]]:
    pos = sum(1 for w in POSITIVE_WORDS if w in haystack)
    neg = sum(1 for w in NEGATIVE_WORDS if w in haystack)
    if pos > neg:
        direction, sentiment = "positive", "bullish"
    elif neg > pos:
        direction, sentiment = "negative", "bearish"
    else:
        direction, sentiment = "mixed", "volatile"

    detected: List[str] = []
    for kw, ticker in COIN_DETECT_RULES:
        if kw in haystack and ticker not in detected:
            detected.append(ticker)
        if len(detected) >= 3:
            break

    if not detected:
        if category == "memecoins":
            detected = ["Мемкоины / Альткоины"]
        else:
            detected = ["BTC", "Альткоины и мемкоины"]

    return sentiment, [CoinImpact(coin=c, direction=direction) for c in detected]


def _translate_to_ru_backup(text: str) -> str:
    """Free backup Russian translation when all AI models are temporarily unreachable."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    # Если текст уже на кириллице — переводить не нужно
    if re.search(r"[а-яА-ЯёЁ]{4,}", cleaned):
        return cleaned
    try:
        import requests

        resp = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": "auto",
                "tl": "ru",
                "dt": "t",
                "q": cleaned[:500],
            },
            timeout=6,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data and isinstance(data[0], list):
                translated = "".join(part[0] for part in data[0] if isinstance(part, list) and part and part[0])
                if translated.strip():
                    return translated.strip()
    except Exception as exc:
        logger.debug("Backup translation failed: %s", exc)
    return cleaned


def fallback_keyword_filter(
    candidates: List[NewsItem],
    settings: Settings,
    reason: str = "",
    translate: bool = True,
) -> DigestResult:
    """Deterministic keyword-based fallback with Russian translation if Gemini API is unavailable."""
    scored: List[tuple[int, str, str, NewsItem]] = []
    for item in candidates:
        haystack = f"{item.title} {item.summary}".lower()
        if NOISE_PATTERNS.search(haystack):
            continue

        score = 0
        matched_cat: Optional[str] = None
        for kw, (weight, kw_cat) in HIGH_IMPACT_KEYWORDS.items():
            if kw in haystack:
                score += weight
                if matched_cat is None:
                    matched_cat = kw_cat

        if item.priority == 1:
            score += 1
        if item.engagement >= 150:
            score += 2

        if score >= max(4, settings.min_importance - 1):
            cat = matched_cat or (
                item.category
                if item.category in {"geopolitics", "macro", "crypto", "memecoins"}
                else "crypto"
            )
            importance = min(10, max(settings.min_importance, score))
            scored.append((importance, cat, haystack, item))

    scored.sort(key=lambda x: (x[0], x[3].published_at.timestamp()), reverse=True)

    result_items: List[AnalyzedNews] = []
    for imp, cat, haystack, item in scored[: settings.max_news_per_digest]:
        sentiment, coin_impacts = _infer_fallback_coin_impacts(haystack, cat)
        title_ru = _translate_to_ru_backup(item.title) if translate else item.title
        raw_summary = item.summary[:220] if item.summary else ""
        summary_ru = _translate_to_ru_backup(raw_summary) if (translate and raw_summary) else raw_summary
        result_items.append(
            AnalyzedNews(
                id=item.id,
                category=cat,
                importance=imp,
                sentiment=sentiment,
                title_ru=title_ru,
                summary_ru=summary_ru,
                crypto_impact_ru="",
                source=item.source,
                url=item.url,
                published_at=item.published_at,
                coin_impacts=coin_impacts,
            )
        )
    return DigestResult(
        market_mood_ru="",
        items=result_items,
        used_ai=False,
        fallback_reason=reason,
    )


def _call_gemini_rest(
    api_key: str,
    model_name: str,
    user_payload: str,
    timeout: int = 45,
) -> str:
    """Call Gemini Developer API directly via HTTPS REST (works with AIza... and AQ... keys)."""
    import requests

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    body = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_payload}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(
        url,
        params={"key": api_key},
        json=body,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")

    payload = resp.json()
    candidates = payload.get("candidates") or []
    if not candidates:
        raise ValueError(f"No candidates in Gemini response: {str(payload)[:250]}")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    text_chunks = [
        p["text"]
        for p in parts
        if isinstance(p, dict) and "text" in p and not p.get("thought")
    ]
    raw_text = "".join(text_chunks).strip()
    if not raw_text:
        raise ValueError("Empty text in Gemini response")
    return raw_text


def analyze_news(candidates: List[NewsItem], settings: Settings) -> DigestResult:
    """Analyze news batch using Gemini API, falling back to keywords on failure."""
    if not candidates:
        return DigestResult(items=[], used_ai=bool(settings.gemini_api_key))

    shortlist = candidates[: settings.max_candidates_for_ai]
    candidates_by_id = {item.id: item for item in shortlist}

    if not settings.gemini_api_key:
        logger.warning("GEMINI_API_KEY not set — using keyword fallback filter.")
        return fallback_keyword_filter(shortlist, settings, reason="GEMINI_API_KEY не задан")

    user_payload = _build_user_payload(shortlist, settings)

    models_to_try: List[str] = []
    for m in (
        settings.gemini_model,
        "gemini-3.5-flash-lite",
        "gemini-flash-lite-latest",
        "gemini-3.5-flash",
        "gemini-3.1-flash-lite",
    ):
        if m and m not in models_to_try:
            models_to_try.append(m)

    last_error = ""
    for model_name in models_to_try:
        try:
            logger.info("Sending %d candidates to Gemini (%s)...", len(shortlist), model_name)
            raw_text = _call_gemini_rest(
                api_key=settings.gemini_api_key,
                model_name=model_name,
                user_payload=user_payload,
                timeout=60,
            )
            digest = _parse_ai_response(raw_text, candidates_by_id, settings)
            logger.info("Gemini (%s) selected %d important items.", model_name, len(digest.items))
            return digest
        except Exception as exc:
            last_error = f"{model_name}: {exc}"
            logger.warning("Gemini request failed (%s): %s", model_name, exc)

    logger.error("All Gemini models failed (%s). Falling back to keyword filter.", last_error)
    return fallback_keyword_filter(shortlist, settings, reason=last_error)
