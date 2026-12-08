#!/usr/bin/env python3
"""
PS5 Stock Watcher для direct.playstation.com/de-de

Открывает в headless-браузере каталог консолей PS5, находит все страницы
консолей и проверяет, видна ли на каждой кнопка «In den Warenkorb»
(или «Jetzt kaufen» / «Vorbestellen»). Если консоль появилась в продаже —
отправляет уведомление в Telegram и/или на e-mail.

Запуск:
    python ps5_watcher.py            # бесконечный цикл (интервал из CHECK_INTERVAL_MIN)
    python ps5_watcher.py --once     # одна проверка (для cron / GitHub Actions)
    python ps5_watcher.py --test     # отправить тестовое уведомление и выйти
"""

import argparse
import json
import os
import random
import re
import smtplib
import sys
import time
from datetime import datetime
from email.mime.text import MIMEText
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ---------------------------------------------------------------- настройки
BASE = "https://direct.playstation.com"
CATALOG_URL = f"{BASE}/de-de/hardware/ps5"

# Страницы, которые проверяются всегда (плюс всё, что найдётся в каталоге)
DEFAULT_PRODUCT_URLS = [
    f"{BASE}/de-de/buy-consoles/playstation5-console-1-tb",
    f"{BASE}/de-de/buy-consoles/playstation5-digital-edition-console-model-group-slim",
    f"{BASE}/de-de/buy-consoles/playstation5-digital-edition-console-825-gb",
    f"{BASE}/de-de/buy-consoles/playstation5-console-1-tb-two-dualsense-wireless-controllers-bundle",
]

BUY_PATTERN = re.compile(r"in den warenkorb|jetzt kaufen|vorbestellen", re.I)
SOLD_OUT_PATTERN = re.compile(r"zurzeit nicht verfügbar|ausverkauft|nicht vorrätig", re.I)

STATE_FILE = Path(os.getenv("STATE_FILE", "ps5_state.json"))
INTERVAL_MIN = float(os.getenv("CHECK_INTERVAL_MIN", "5"))
# Если задано — проверяются только консоли, в названии/URL которых есть одно из слов
ONLY_KEYWORDS = [k.strip().lower() for k in os.getenv("ONLY_KEYWORDS", "").split(",") if k.strip()]

TG_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TG_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
EMAIL_TO = os.getenv("EMAIL_TO", "")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


# ---------------------------------------------------------------- уведомления
def send_telegram(text: str) -> None:
    if not (TG_TOKEN and TG_CHAT_ID):
        return
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT_ID, "text": text, "disable_web_page_preview": False},
            timeout=20,
        )
        r.raise_for_status()
        log("Telegram: отправлено")
    except Exception as e:
        log(f"Telegram: ошибка {e}")


def send_email(subject: str, text: str) -> None:
    if not (SMTP_USER and SMTP_PASSWORD and EMAIL_TO):
        return
    try:
        msg = MIMEText(text, "plain", "utf-8")
        msg["Subject"] = subject
        msg["From"] = SMTP_USER
        msg["To"] = EMAIL_TO
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.starttls()
            s.login(SMTP_USER, SMTP_PASSWORD)
            s.sendmail(SMTP_USER, [a.strip() for a in EMAIL_TO.split(",")], msg.as_string())
        log("E-mail: отправлено")
    except Exception as e:
        log(f"E-mail: ошибка {e}")


def notify(subject: str, text: str) -> None:
    if not (TG_TOKEN and TG_CHAT_ID) and not (SMTP_USER and SMTP_PASSWORD and EMAIL_TO):
        log("ВНИМАНИЕ: не настроен ни Telegram, ни e-mail — уведомление только в консоль")
    log(f"УВЕДОМЛЕНИЕ: {subject}\n{text}")
    send_telegram(f"{subject}\n\n{text}")
    send_email(subject, text)


# ---------------------------------------------------------------- состояние
def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text("utf-8"))
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")


# ---------------------------------------------------------------- проверка
def accept_cookies(page) -> None:
    for sel in ["#onetrust-accept-btn-handler", "button:has-text('Alle akzeptieren')",
                "button:has-text('Akzeptieren')"]:
        try:
            btn = page.locator(sel).first
            if btn.is_visible(timeout=1500):
                btn.click()
                return
        except Exception:
            pass


def in_queue(page) -> bool:
    """PlayStation Direct во время дропов ставит покупателей в очередь queue-it."""
    return "queue-it" in page.url or "queue" in page.url.split("?")[0].split("/")[2]


def discover_products(page) -> list[str]:
    urls = set(DEFAULT_PRODUCT_URLS)
    try:
        page.goto(CATALOG_URL, wait_until="domcontentloaded", timeout=60000)
        accept_cookies(page)
        page.wait_for_timeout(5000)
        hrefs = page.eval_on_selector_all(
            "a[href*='/buy-consoles/']", "els => els.map(e => e.href)")
        for h in hrefs:
            h = h.split("?")[0].split("#")[0]
            if "/de-de/buy-consoles/" in h and "playstation5" in h.lower():
                urls.add(h)
    except Exception as e:
        log(f"Каталог не загрузился ({e}), проверяю только стандартный список")
    urls = sorted(urls)
    if ONLY_KEYWORDS:
        urls = [u for u in urls if any(k in u.lower() for k in ONLY_KEYWORDS)]
    return urls


def check_product(page, url: str) -> dict:
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    accept_cookies(page)
    if in_queue(page):
        return {"status": "queue", "title": url.rsplit("/", 1)[-1]}
    # даём JS отрисовать блок покупки
    try:
        page.wait_for_selector("h1", timeout=15000)
    except PWTimeout:
        pass
    page.wait_for_timeout(4000)

    title = url.rsplit("/", 1)[-1]
    try:
        t = page.locator("h1").first.inner_text(timeout=3000).strip()
        if t:
            title = t
    except Exception:
        pass

    # Видимые кнопки «купить»
    buy_visible = False
    for loc in [page.get_by_role("button", name=BUY_PATTERN),
                page.get_by_role("link", name=BUY_PATTERN)]:
        try:
            for i in range(loc.count()):
                el = loc.nth(i)
                if el.is_visible() and el.is_enabled():
                    buy_visible = True
                    break
        except Exception:
            pass
        if buy_visible:
            break

    # Видимый текст «нет в наличии»
    sold_out_visible = False
    try:
        so = page.get_by_text(SOLD_OUT_PATTERN)
        for i in range(so.count()):
            if so.nth(i).is_visible():
                sold_out_visible = True
                break
    except Exception:
        pass

    if buy_visible:
        status = "in_stock"
    elif sold_out_visible:
        status = "sold_out"
    else:
        status = "unknown"
    return {"status": status, "title": title}


def run_check() -> None:
    state = load_state()
    found = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(user_agent=USER_AGENT, locale="de-DE",
                                  viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        urls = discover_products(page)
        log(f"Проверяю {len(urls)} консолей")
        for url in urls:
            try:
                res = check_product(page, url)
            except Exception as e:
                log(f"  ошибка на {url}: {e}")
                continue
            prev = state.get(url, {}).get("status")
            log(f"  {res['status']:9} | {res['title']}")
            if res["status"] in ("in_stock", "queue") and prev != res["status"]:
                found.append((res, url))
            state[url] = {"status": res["status"], "title": res["title"],
                          "checked": datetime.now().isoformat(timespec="seconds")}
            page.wait_for_timeout(random.randint(1500, 4000))
        browser.close()
    save_state(state)

    if found:
        lines = []
        for res, url in found:
            label = "В ПРОДАЖЕ" if res["status"] == "in_stock" else "Открыта очередь (queue-it)"
            lines.append(f"• {res['title']} — {label}\n  {url}")
        notify("🎮 PS5 доступна на PlayStation Direct!", "\n\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="одна проверка и выход")
    ap.add_argument("--test", action="store_true", help="тестовое уведомление")
    args = ap.parse_args()

    if args.test:
        notify("✅ PS5 Watcher: тест", "Если вы это читаете — уведомления настроены правильно.")
        return
    if args.once:
        run_check()
        return
    log(f"Старт. Интервал ~{INTERVAL_MIN} мин. Ctrl+C — остановить.")
    while True:
        try:
            run_check()
        except Exception as e:
            log(f"Ошибка проверки: {e}")
        time.sleep(max(60, INTERVAL_MIN * 60 + random.randint(-30, 30)))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
