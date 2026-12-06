# 🌐 Crypto & Geopolitics Telegram News Bot

Telegram-бот на Python + **GitHub Actions**, который каждые **30 минут** собирает новости по геополитике, макроэкономике и криптовалютному рынку из десятков источников, отсеивает шум с помощью **Gemini AI**, переводит на русский, оценивает влияние на крипторынок и присылает один аккуратный дайджест в Telegram (только если нашлись действительно важные новости).

Работает **полностью бесплатно на GitHub Actions** — собственный сервер/VPS не нужен.

---

## 📡 Откуда бот берёт новости

1. **Крипто-СМИ (RSS):** CoinDesk, Cointelegraph, The Block, Decrypt, CryptoSlate, Watcher.Guru.
2. **Геополитика и макроэкономика (RSS):** BBC World, Al Jazeera, CNBC World, CNBC Economy, MarketWatch.
3. **Google News агрегаторы:** свежие материалы Reuters, Bloomberg, WSJ, FT, AP по запросам санкций, пошлин, ФРС, инфляции, войн, нефти, BTC/ETH/ETF/SEC.
4. **Reddit:** `r/CryptoCurrency`, `r/Bitcoin`, `r/geopolitics`, `r/worldnews`, `r/Economics`.
5. **X (Twitter) и дополнительные сигналы (опционально):**
   - **CryptoPanic API** (бесплатный тариф) — агрегирует срочные крипто-новости и сигналы из X/Twitter.
   - **Произвольные RSS-ленты (`EXTRA_RSS_FEEDS`)** — можно подключить любые X-аккаунты (например, `@WatcherGuru`, `@DeItaone`, `@tier10k`, `@unusual_whales`) через [RSS.app](https://rss.app/) или свой RSSHub/Nitter.

---

## 🚀 Пошаговый запуск через GitHub (10 минут)

### Шаг 1. Создайте Telegram-бота
1. Откройте [@BotFather](https://t.me/BotFather) в Telegram и отправьте `/newbot`.
2. Придумайте имя и username бота (должен заканчиваться на `bot`).
3. Скопируйте выданный **токен** (`TELEGRAM_BOT_TOKEN`).
4. **Обязательно** перейдите в своего нового бота и нажмите **Start** (`/start`), иначе бот не сможет писать вам первым.

### Шаг 2. Узнайте свой `TELEGRAM_CHAT_ID`
- **Для личных сообщений:** напишите [@userinfobot](https://t.me/userinfobot) — он сразу пришлёт ваш числовой `Id`.
- **Для канала или группы:** добавьте своего бота в канал/группу администратором и узнайте ID (обычно начинается с `-100...`, можно переслать сообщение из канала в [@username_to_id_bot](https://t.me/username_to_id_bot)).

### Шаг 3. Получите бесплатный ключ Gemini AI
1. Перейдите в [Google AI Studio](https://aistudio.google.com/apikey).
2. Нажмите **Create API key** и скопируйте ключ (`GEMINI_API_KEY`).
3. Бот делает всего **1 запрос каждые 30 минут** (максимум 48 запросов в сутки), что с запасом укладывается в бесплатный лимит Gemini API.

> Если ключ не указывать или временно закончится квота, бот автоматически переключится на резервный фильтр по ключевым словам.

### Шаг 4. Загрузите проект на GitHub
1. Создайте новый репозиторий на [GitHub](https://github.com/new) (можно **Public** — тогда минуты GitHub Actions вообще безлимитные; в **Private** доступно 2000 бесплатных минут/мес, а боту нужно ~700 минут/мес).
2. Загрузите файлы этого проекта в репозиторий:
   ```bash
   git init
   git add .
   git commit -m "Initial commit: crypto & geopolitics news bot"
   git branch -M main
   git remote add origin https://github.com/<ВАШ_НИК>/<ВАШ_РЕПОЗИТОРИЙ>.git
   git push -u origin main
   ```

### Шаг 5. Добавьте секреты в GitHub
Откройте в репозитории: **Settings → Secrets and variables → Actions → Secrets → New repository secret** и добавьте:

| Имя секрета | Обязательно? | Описание |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | **Да** | Токен от @BotFather |
| `TELEGRAM_CHAT_ID` | **Да** | Ваш Chat ID или ID канала (`-100...`) |
| `GEMINI_API_KEY` | **Рекомендуется** | Ключ из Google AI Studio для AI-отбора и перевода |
| `CRYPTOPANIC_API_KEY` | Нет | Бесплатный ключ с [cryptopanic.com/developers/api](https://cryptopanic.com/developers/api/) |
| `EXTRA_RSS_FEEDS` | Нет | Доп. RSS-ленты (например, X-аккаунты через RSS.app) через запятую: `WatcherGuru\|https://...,DeItaone\|https://...` |
| `TELEGRAM_TOPIC_ID` | Нет | ID темы, если отправляете в супергруппу с топиками |

### Шаг 6. (Опционально) Настройте часовой пояс и строгость фильтра
В разделе **Settings → Secrets and variables → Actions → Variables** можно добавить:
- `TIMEZONE_OFFSET` — смещение часового пояса в часах (по умолчанию `3` для Москвы; например, `5` для UTC+5).
- `MIN_IMPORTANCE` — минимальная важность новости от `1` до `10` (по умолчанию `6`; поставьте `7` или `8`, если хотите меньше новостей, но только самые громкие).
- `MAX_NEWS_PER_DIGEST` — максимум новостей в одном дайджесте (по умолчанию `7`).

### Шаг 7. Включите права на запись и сделайте первый тестовый запуск
1. Откройте **Settings → Actions → General → Workflow permissions**, выберите **Read and write permissions** и нажмите **Save** (нужно, чтобы бот сохранял `data/seen_news.json` и не присылал дубли).
2. Перейдите во вкладку **Actions → Crypto & Geopolitics News Bot → Run workflow**.
3. Можно сначала поставить галочку `dry_run = true`, чтобы посмотреть собранный дайджест в логах, а затем запустить с `dry_run = false` — сообщение придёт в Telegram!

Дальше бот будет автоматически запускаться каждые 30 минут по расписанию.

---

## 💻 Локальный запуск (для проверки на компьютере)

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env
# Заполните ключи в .env

# Тестовый прогон (вывод в консоль, без отправки в Telegram)
python -m src.main --dry-run

# Боевой запуск
python -m src.main
```

Запуск юнит-тестов:
```bash
pytest -v
```

---

## ℹ️ Полезные заметки о GitHub Actions
- **Расписание `*/30 * * * *`**: в часы пиковой нагрузки GitHub может запускать cron-задачи с задержкой на 3–12 минут — это нормальная особенность GitHub Actions.
- **Автосохранение истории (`data/seen_news.json`)**: бот хранит хэши и заголовки просмотренных новостей за последние 7 дней, чтобы не присылать дубли и не тратить лимит Gemini на уже проверенные статьи. Коммиты с `[skip ci]` также предотвращают автоматическое отключение расписания GitHub спустя 60 дней неактивности.
- **Про X (Twitter)**: официальное чтение API X платное ($200/мес). Чтобы получать посты из X бесплатно, бот использует Google News + Watcher.Guru + опциональный CryptoPanic + поддержку `EXTRA_RSS_FEEDS` (куда можно вставить RSS-ссылки на нужные X-аккаунты из RSS.app или RSSHub).
