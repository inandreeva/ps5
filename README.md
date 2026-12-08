# PS5 Watcher — оповещение о появлении PS5 на PlayStation Direct (DE)

Бот проверяет все консоли PS5 в магазине PlayStation Direct Germany
(`direct.playstation.com/de-de/hardware/ps5` — именно там продаёт Sony, сайт
`playstation.com/de-de` ведёт туда) и присылает сообщение в Telegram и/или
на почту, когда у любой консоли появляется кнопка «In den Warenkorb» /
«Jetzt kaufen» или открывается очередь queue-it. Повторно об одной и той же
консоли не пишет, пока она снова не пропадёт из продажи.

## 1. Telegram (2 минуты)
1. В Telegram напишите **@BotFather** → `/newbot` → получите токен.
2. Напишите своему новому боту любое сообщение (например `/start`).
3. Откройте в браузере `https://api.telegram.org/bot<ТОКЕН>/getUpdates`
   и найдите `"chat":{"id": ...}` — это ваш `TELEGRAM_CHAT_ID`.

## 2. E-mail (по желанию)
Для Gmail: включите двухэтапную аутентификацию и создайте «Пароль приложения»
(Google-аккаунт → Безопасность → Пароли приложений). Его и укажите в `SMTP_PASSWORD`.

## 3. Запуск на своём компьютере
```bash
pip install -r requirements.txt
playwright install chromium
cp .env.example .env        # заполните токены
python ps5_watcher.py --test   # проверить, что уведомления приходят
python ps5_watcher.py          # следить (каждые ~5 минут)
```
Компьютер должен быть включён. Для Windows: `copy .env.example .env`.

## 4. Или бесплатно в облаке через GitHub Actions (компьютер не нужен)
1. Создайте приватный репозиторий на GitHub и загрузите туда все файлы
   (вместе с папкой `.github`).
2. Settings → Secrets and variables → Actions → New repository secret:
   `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` (и при желании `SMTP_USER`,
   `SMTP_PASSWORD`, `EMAIL_TO`).
3. Вкладка Actions → «PS5 stock watcher» → Run workflow — проверить.
   Дальше проверка запускается сама примерно каждые 10 минут.

## Настройки
- `CHECK_INTERVAL_MIN` — интервал в минутах (не ставьте меньше 2–3, иначе сайт может заблокировать).
- `ONLY_KEYWORDS` — следить только за некоторыми моделями, например `digital` или `pro`.

## Важно
- Сайт защищён от ботов; если в логе все статусы `unknown`, попробуйте
  запуск на домашнем компьютере (IP дата-центров GitHub иногда блокируются).
- Покупка на PlayStation Direct требует входа в аккаунт PSN, войдите заранее.
# ps5
