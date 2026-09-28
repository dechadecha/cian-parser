import asyncio
import ipaddress
import os
import random
import socket
import time
from urllib.parse import urlparse
from playwright.async_api import async_playwright, Page

try:
    from playwright_stealth import stealth_async
    HAS_STEALTH = True
except ImportError:
    HAS_STEALTH = False

import config

# UA должен совпадать с версией реального Chromium (Playwright 1.63 → Chrome 153).
# Устаревший/чужой UA (Firefox на движке Chromium) — прямой сигнал бота для WAF.
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/153.0.0.0 Safari/537.36",
]

# Полноценный Chromium в new headless вместо урезанного chrome-headless-shell.
# С сентября 2026 WAF ЦИАН режет headless-shell (и старый Chromium 124) с ЛЮБОГО
# IP, а полноценный Chromium 153 пропускает — и через пул proxys.io, и напрямую.
BROWSER_CHANNEL = "chromium"

PROXIES_FILE = os.path.join(os.path.dirname(__file__), "proxies.txt")
# Креды прокси берутся ИЗ САМОГО ЛИСТА (формат host:port:user:pass).
# Для «коротких» строк host:port можно задать общие креды через env
# (необязательно) — иначе такие строки идут без авторизации.
PROXY_USERNAME = os.getenv("PROXY_USERNAME", "")
PROXY_PASSWORD = os.getenv("PROXY_PASSWORD", "")

# Максимум прокси на ОДНУ страницу. Если за столько не загрузилось —
# проблема в самой странице (битый URL / geo-блок / тяжёлая), перебор
# тысячи прокси не поможет. Лучше SKIP и добрать позже «Докачкой».
MAX_PROXY_ATTEMPTS = 6

# Отдельный прокси для ЦИАН (напр. socks5://127.0.0.1:1080 — SSH-туннель на
# зарубежный сервер). В сентябре 2026 WAF ЦИАН забанил весь пул proxys.io,
# а с зарубежного IP ЦИАН открывается нормально. Пусто — ЦИАН идёт через общий пул.
CIAN_PROXY = os.getenv("CIAN_PROXY", "")
CIAN_PROXY_ATTEMPTS = 3

# Признаки страницы-блокировки вместо контента (WAF ЦИАН, капча Яндекса).
# Такая страница весит ~20 КБ и без проверки уходила бы в парсинг как данные.
BLOCK_MARKERS = ("cian_waf_block", "Обнаружен подозрительный трафик", "showcaptcha")

# Экономия трафика: эти типы ресурсов не нужны для парсинга текста.
# Режем их на лету → −70-80% трафика (важно для резидентных прокси с лимитом).
# Скрипты/XHR НЕ режем — SPA-сайты застройщиков без них не отрендерят данные.
# CSS тоже НЕ режем: SPA-роутеры (напр. gk-example.ru) при упавшем stylesheet
# падают в 404-заглушку вместо контента; сами CSS лёгкие.
BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}


class UnsafeUrlError(Exception):
    pass


class BlockedError(Exception):
    """Источник отдал страницу блокировки/капчи вместо контента."""
    pass


def _is_cian(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "cian.ru" or host.endswith(".cian.ru")


def _check_blocked(content: str, final_url: str):
    if "showcaptcha" in final_url or any(m in content for m in BLOCK_MARKERS):
        raise BlockedError(f"страница блокировки/капчи ({final_url[:80]})")


def _proxy_attempts(url: str) -> tuple[list, bool]:
    """Список прокси для попыток и можно ли падать на прямое подключение.
    ЦИАН при заданном CIAN_PROXY — только через него: напрямую с ВПС ЦИАН
    отдаёт 403, а общий пул забанен WAF."""
    if CIAN_PROXY and _is_cian(url):
        return [{"server": CIAN_PROXY}] * CIAN_PROXY_ATTEMPTS, False
    proxies = load_proxies()
    if not proxies:
        return [], True
    # Случайный старт чтобы не всегда бить в один прокси;
    # берём только первые MAX_PROXY_ATTEMPTS — не перебираем тысячу
    start = random.randint(0, len(proxies) - 1)
    ordered = proxies[start:] + proxies[:start]
    return ordered[:MAX_PROXY_ATTEMPTS], True


def _assert_safe_url(url: str):
    """
    Защита от SSRF: URL из таблицы могут редактировать люди с доступом
    к Google Sheets, не только мы. Не даём Playwright сходить на
    localhost/внутренние сети/облачные метадата-эндпоинты ВПС.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeUrlError(f"Недопустимая схема URL: {url}")
    host = parsed.hostname
    if not host:
        raise UnsafeUrlError(f"Не удалось определить хост: {url}")

    try:
        ip = ipaddress.ip_address(host)
        ips = [ip]
    except ValueError:
        try:
            ips = [ipaddress.ip_address(info[4][0]) for info in socket.getaddrinfo(host, None)]
        except socket.gaierror as e:
            raise UnsafeUrlError(f"Не удалось разрешить хост {host}: {e}")

    for ip in ips:
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_reserved or ip.is_multicast or ip.is_unspecified):
            raise UnsafeUrlError(f"URL ведёт на внутренний/служебный адрес ({host} -> {ip}): {url}")


def _proxy_entry(server: str) -> dict:
    """Общие креды из env (необязательны) — для строк без встроенной пары."""
    entry = {"server": server}
    if PROXY_USERNAME:
        entry["username"] = PROXY_USERNAME
        entry["password"] = PROXY_PASSWORD
    return entry


def load_proxies() -> list[dict]:
    """
    Читает proxies.txt. Поддерживает форматы:
      host:port:username:password    — свои credentials (основной формат)
      host:port                      — без авторизации (или общие креды из env)
      http://host:port               — без авторизации (или общие креды из env)
    """
    proxies = []
    if not os.path.exists(PROXIES_FILE):
        return proxies
    with open(PROXIES_FILE) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("http"):
                proxies.append(_proxy_entry(line))
            else:
                parts = line.split(":")
                if len(parts) == 4:
                    host, port, user, pwd = parts
                    proxies.append({"server": f"http://{host}:{port}", "username": user, "password": pwd})
                elif len(parts) == 2:
                    proxies.append(_proxy_entry(f"http://{line}"))
    return proxies


async def _apply_stealth(page: Page):
    await page.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
        Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3]});
        Object.defineProperty(navigator, 'languages', {get: () => ['ru-RU','ru','en-US']});
        window.chrome = {runtime: {}};
    """)


async def _fetch_with_proxy(url: str, proxy: dict | None, wait_selector: str, timeout: int, block_scripts: bool = False) -> str:
    launch_kwargs = {
        "headless": True,
        "channel": BROWSER_CHANNEL,
        "args": [
            "--no-sandbox",
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",
        ],
    }
    if proxy:
        launch_kwargs["proxy"] = proxy
        print(f"  proxy: {proxy['server']}")
    else:
        print(f"  proxy: нет (прямое подключение)")

    async with async_playwright() as p:
        browser = await p.chromium.launch(**launch_kwargs)
        context = await browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            viewport={"width": 1440, "height": 900},
            extra_http_headers={
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            },
        )
        # Экономия трафика: блокируем тяжёлые ресурсы (картинки/медиа/шрифты/css).
        # Для ЦИАН (SSR — данные уже в HTML) дополнительно режем скрипты.
        blocked = BLOCKED_RESOURCE_TYPES | ({"script"} if block_scripts else set())
        async def _block_heavy(route):
            if route.request.resource_type in blocked:
                await route.abort()
            else:
                await route.continue_()
        await context.route("**/*", _block_heavy)

        page = await context.new_page()

        if HAS_STEALTH:
            await stealth_async(page)
        else:
            await _apply_stealth(page)

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector, timeout=15000)
                except Exception:
                    pass
            else:
                try:
                    await page.wait_for_load_state("networkidle", timeout=15000)
                except Exception:
                    pass
                # SPA-сайты (напр. gk-example.ru) сначала рисуют 404-заглушку,
                # контент дорисовывает JS. Ждём пока текст страницы вырастет.
                try:
                    await page.wait_for_function(
                        "document.body && document.body.innerText.length > 3000",
                        timeout=15000,
                    )
                except Exception:
                    pass
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
            await asyncio.sleep(1.5)
            html = await page.content()
            _check_blocked(html, page.url)
        finally:
            await browser.close()
    return html


async def fetch_page(url: str, wait_selector: str = None, timeout: int = 30000, block_scripts: bool = False) -> str:
    """
    Перебирает все прокси из proxies.txt по очереди (случайный стартовый индекс).
    Если ни один не сработал — пробует прямое подключение.
    Бросает исключение только если всё провалилось.
    block_scripts=True — резать JS (для ЦИАН; сайтам застройщиков НЕ ставить).
    """
    _assert_safe_url(url)
    attempts, direct_ok = _proxy_attempts(url)
    if not attempts:
        return await _fetch_with_proxy(url, None, wait_selector, timeout, block_scripts)

    last_error = None
    for i, proxy in enumerate(attempts, 1):
        try:
            html = await _fetch_with_proxy(url, proxy, wait_selector, timeout, block_scripts)
            return html
        except Exception as e:
            err_msg = str(e)
            if isinstance(e, BlockedError):
                print(f"  ↳ прокси {i} из {len(attempts)}: БЛОКИРОВКА — {err_msg[:80]}")
            elif "ERR_TUNNEL_CONNECTION_FAILED" in err_msg or "402" in err_msg:
                print(f"  ↳ прокси {i} из {len(attempts)}: туннель заблокирован...")
            else:
                print(f"  ↳ прокси {i} из {len(attempts)}: {type(e).__name__}: {err_msg[:80]}")
            last_error = e

    if not direct_ok:
        raise Exception(f"ЦИАН-прокси не отдал страницу. Последняя ошибка: {last_error}")

    # Fallback: без прокси
    print(f"  ↳ все прокси провалились, пробуем без прокси...")
    try:
        return await _fetch_with_proxy(url, None, wait_selector, timeout, block_scripts)
    except Exception as e:
        raise Exception(f"Все прокси и прямое подключение провалились. Последняя ошибка: {last_error}") from e


def fetch_page_sync(url: str, wait_selector: str = None, block_scripts: bool = False) -> str:
    return asyncio.run(fetch_page(url, wait_selector, block_scripts=block_scripts))


async def _fetch_innertext(url: str, proxy: dict | None, wait_selector: str, timeout: int) -> str:
    """Загружает SPA-страницу и возвращает innerText (для Яндекс Недвижимости)."""
    launch_kwargs = {
        "headless": True,
        "channel": BROWSER_CHANNEL,
        "args": ["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"],
    }
    if proxy:
        launch_kwargs["proxy"] = proxy

    async with async_playwright() as p:
        browser = await p.chromium.launch(**launch_kwargs)
        context = await browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            locale="ru-RU",
            timezone_id="Europe/Moscow",
            viewport={"width": 1440, "height": 900},
        )
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector, timeout=15000)
                except Exception:
                    pass
            else:
                try:
                    await page.wait_for_load_state("networkidle", timeout=15000)
                except Exception:
                    pass
            await asyncio.sleep(2)
            text = await page.evaluate("document.body.innerText")
            _check_blocked(text, page.url)
        finally:
            await browser.close()
    return text


async def fetch_innertext(url: str, wait_selector: str = None, timeout: int = 30000) -> str:
    """Перебирает прокси и возвращает innerText страницы (для SPA как Яндекс)."""
    _assert_safe_url(url)
    attempts, direct_ok = _proxy_attempts(url)
    if not attempts:
        return await _fetch_innertext(url, None, wait_selector, timeout)

    last_error = None
    for i, proxy in enumerate(attempts, 1):
        try:
            return await _fetch_innertext(url, proxy, wait_selector, timeout)
        except Exception as e:
            print(f"  ↳ прокси {i} из {len(attempts)}: {type(e).__name__}: {str(e)[:80]}")
            last_error = e

    if not direct_ok:
        raise Exception(f"ЦИАН-прокси не отдал страницу. Последняя ошибка: {last_error}")

    try:
        return await _fetch_innertext(url, None, wait_selector, timeout)
    except Exception as e:
        raise Exception(f"Все прокси провалились. Последняя ошибка: {last_error}") from e


def fetch_innertext_sync(url: str, wait_selector: str = None) -> str:
    return asyncio.run(fetch_innertext(url, wait_selector))


def random_delay():
    delay = random.uniform(config.DELAY_MIN, config.DELAY_MAX)
    print(f"  pause {delay:.1f}s...")
    time.sleep(delay)
