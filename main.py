"""
Главный скрипт: читает Справочник_проектов -> парсит ЦИАН -> пишет в Google Sheets.

Запуск:
    python main.py              -- все проекты
    python main.py "Alia"       -- фильтр по имени
    python main.py --limit 2    -- первые N проектов
"""

import sys
import os
import signal
import traceback

import sheets
import browser
import cian_parser
import village_parser
import commercial_parser
import site_parser
import yandex_parser

# URL-паттерны для роутинга на нужный парсер ЦИАН
_VILLAGE_PATTERNS = ("kottedzhnyj-poselok", "zemelnyy-uchastok")
_COMMERCIAL_PATTERNS = (
    "biznes-centr", "torgovyy-centr", "torgovyy-kompleks",
    "skladskoy-kompleks", "ofisno-skladskoy-kompleks",
    "proizvodstvenno-skladskoy-kompleks",
)


def _url_type(url: str) -> str:
    """Определяет тип объекта по URL ЦИАН."""
    for pat in _VILLAGE_PATTERNS:
        if pat in url:
            return "village"
    for pat in _COMMERCIAL_PATTERNS:
        if pat in url:
            return "commercial"
    return "zhk"


def _has_source(p: dict) -> bool:
    """Есть ли у проекта хоть один рабочий источник (ЦИАН / сайт / Яндекс)."""
    return (p["циан_url"].startswith("http")
            or p.get("сайт_url", "").startswith("http")
            or p.get("яндекс_url", "").startswith("http"))


def _empty_data(name: str, site_url: str = "") -> dict:
    """Пустой скелет строки Библиотеки — когда ЦИАН нет, поля заполнит сайт/Яндекс."""
    return {
        "проект": name, "циан_url": "", "сайт_url": site_url,
        "застройщик": "", "рассрочка": "", "ипотека": "",
        "наличие_лотов": "", "этажность": "", "цены": "", "срок_сдачи": "",
        "инфраструктура": "", "видовые_паркинг": "", "метро": "",
        "статус_дома": "", "акции": "", "утп": "", "комментарии": "",
    }

PIDFILE = "/tmp/cian_parser.pid"

CIAN_READY_SELECTOR = (
    "[data-name='OffersHeader'], "
    "[data-name='Price'], "
    "[data-name='NewbuildingName'], "
    "h1"
)

def write_pid():
    """Убиваем старый процесс если есть, записываем свой PID."""
    if os.path.exists(PIDFILE):
        try:
            old_pid = int(open(PIDFILE).read().strip())
            os.kill(old_pid, signal.SIGTERM)
            print(f"Остановлен старый процесс PID={old_pid}")
        except (ProcessLookupError, ValueError):
            pass
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))


def remove_pid():
    try:
        os.remove(PIDFILE)
    except FileNotFoundError:
        pass


def fetch_with_retry(url: str, wait_selector: str = None, block_scripts: bool = False,
                     min_len: int = 5000, tries: int = 1) -> str | None:
    """Загружает страницу (перебор прокси — внутри browser).

    ЦИАН для ЖК иногда отдаёт «лёгкую» неполную страницу (~40 КБ вместо ~700 КБ,
    без таблицы лотов/характеристик) — зависит от прокси/кэша. Если пришла
    короче min_len — пробуем ещё раз другим прокси (до tries раз). Полную не
    дождались — возвращаем лучшую из полученных (лучше, чем ничего)."""
    best = None
    for attempt in range(max(1, tries)):
        try:
            html = browser.fetch_page_sync(url, wait_selector=wait_selector, block_scripts=block_scripts)
        except Exception as e:
            print(f"  ⚠️  Не удалось загрузить: {str(e)[:120]}")
            continue
        if len(html) < 5000:
            print(f"  ⚠️  Страница слишком короткая ({len(html)} байт) — возможно блокировка")
            continue
        if len(html) >= min_len:
            return html
        best = html  # неполная, но приемлемая — запомним и попробуем ещё
        if attempt < tries - 1:
            print(f"  ⚠️  Неполная страница ({len(html)//1000} КБ), пробуем другой прокси ({attempt+1}/{tries})")
    return best


def run(filter_name: str = None, limit: int = None, resume: bool = False):
    write_pid()
    try:
        _run(filter_name, limit, resume)
    finally:
        remove_pid()


def _run(filter_name: str = None, limit: int = None, resume: bool = False):
    print("Подключаемся к Google Sheets...")
    ss = sheets.get_spreadsheet()
    sheets.ensure_sheet_headers(ss)

    projects = sheets.read_справочник(ss)
    print(f"Найдено проектов: {len(projects)}")

    # Оставляем проекты, у которых есть хотя бы один источник
    projects = [p for p in projects if _has_source(p)]
    with_cian = sum(1 for p in projects if p["циан_url"].startswith("http"))
    print(f"К обработке: {len(projects)} (с ЦИАН: {with_cian}, "
          f"только сайт/Яндекс: {len(projects) - with_cian})")

    if filter_name:
        projects = [p for p in projects if filter_name.lower() in p["проект"].lower()]
        print(f"После фильтра: {len(projects)}")

    if resume:
        statuses = sheets.read_raw_statuses(ss)
        before = len(projects)
        projects = [p for p in projects if statuses.get(p["проект"]) != "OK"]
        print(f"Режим докачки: пропускаем уже OK, осталось {len(projects)} из {before}")

    if limit:
        projects = projects[:limit]
        print(f"Лимит: {limit}")

    if not projects:
        print("Нет проектов для обработки.")
        return

    ok, failed, skipped = 0, [], []

    for i, proj in enumerate(projects, 1):
        name = proj["проект"]
        url = proj["циан_url"]
        print(f"\n[{i}/{len(projects)}] {name}")
        print(f"  {url}")

        has_cian = url.startswith("http")
        html = None
        cian_text = None
        obj_type = None
        cian_failed = False

        if has_cian:
            obj_type = _url_type(url)
            print(f"  тип: {obj_type}")
            if obj_type == "zhk":
                # ЦИАН-ЖК: требуем полную страницу (лёгкий ~40КБ вариант без
                # таблицы лотов отбраковываем и берём другой прокси)
                html = fetch_with_retry(url, wait_selector=CIAN_READY_SELECTOR,
                                        block_scripts=True, min_len=120000, tries=4)
            else:
                # КП и коммерция — SPA, берём innerText (JS нужен)
                try:
                    cian_text = browser.fetch_innertext_sync(url)
                    if not cian_text or len(cian_text) < 500:
                        cian_text = None
                except Exception as e:
                    print(f"  ⚠️  innerText ошибка: {str(e)[:80]}")
                    cian_text = None
            cian_ok = (html is not None) if obj_type == "zhk" else (cian_text is not None)
            cian_failed = not cian_ok
        else:
            print(f"  ЦИАН нет — якорь по сайту/Яндексу")

        if cian_failed:
            # ЦИАН был задан, но не загрузился → SKIP (как раньше)
            print(f"  SKIP — не удалось загрузить страницу ЦИАН")
            skipped.append(name)
            sheets.upsert_raw(ss, name, url, "", "", status="SKIP")
        else:
            try:
                from bs4 import BeautifulSoup

                # ── Базовая строка: из ЦИАН, либо пустой скелет ──
                if not has_cian:
                    raw_text = ""
                    data = _empty_data(name, proj.get("сайт_url", ""))
                elif obj_type == "zhk":
                    raw_text = BeautifulSoup(html, "html.parser").get_text(" ")[:8000]
                    data = cian_parser.parse_cian_page(html, name, url, proj.get("сайт_url", ""))
                elif obj_type == "village":
                    raw_text = cian_text[:8000]
                    data = village_parser.parse_village_page(cian_text, name, url, proj.get("сайт_url", ""))
                else:  # commercial
                    raw_text = cian_text[:8000]
                    data = commercial_parser.parse_commercial_page(cian_text, name, url, proj.get("сайт_url", ""))

                # Парсинг сайта застройщика
                site_url = proj.get("сайт_url", "")
                site_data = {}
                raw_site_text = ""
                if site_url.startswith("http"):
                    print(f"  Парсим сайт: {site_url}")
                    browser.random_delay()
                    site_html = fetch_with_retry(site_url)
                    if site_html:
                        raw_site_text = site_parser.clean_raw_text(
                            BeautifulSoup(site_html, "html.parser").get_text(" ")
                        )[:8000]
                        site_data = site_parser.parse_site_page(site_html)
                        print(f"  Сайт OK | метро={site_data.get('метро') or '—'} | сдача={site_data.get('срок_сдачи') or '—'}")
                    else:
                        print(f"  Сайт: не удалось загрузить")

                # Парсинг Яндекс Недвижимости (SPA — берём innerText)
                yandex_url = proj.get("яндекс_url", "")
                yandex_data = {}
                if yandex_url.startswith("http"):
                    print(f"  Парсим Яндекс: {yandex_url}")
                    browser.random_delay()
                    try:
                        yandex_text = browser.fetch_innertext_sync(
                            yandex_url, wait_selector="[class*='SiteCard']"
                        )
                        if yandex_text and len(yandex_text) > 500:
                            yandex_data = yandex_parser.parse_yandex_page(yandex_text)
                            print(f"  Яндекс OK | метро={yandex_data.get('метро') or '—'} | цена={yandex_data.get('цены') or '—'}")
                        else:
                            print(f"  Яндекс: страница не загрузилась")
                    except Exception as e:
                        print(f"  Яндекс: ошибка {str(e)[:80]}")

                # Нет ЦИАН И сайт/Яндекс не дали данных → не пишем пустую строку
                if not has_cian and not site_data and not yandex_data:
                    print(f"  SKIP — нет ЦИАН, сайт/Яндекс не дали данных")
                    skipped.append(name)
                    sheets.upsert_raw(ss, name, url, "", "", status="SKIP")
                    if i < len(projects):
                        browser.random_delay()
                    continue

                sheets.upsert_raw(ss, name, url, raw_text, raw_site_text, status="OK")

                # Мерж 3 источников (ЦИАН + сайт + Яндекс). ЦИАН — эталон-база;
                # сайт и Яндекс ДОБИРАЮТ только уникальное (дедуп до уровня
                # пунктов/фраз). Если ЦИАН по полю пуст — база берётся из
                # первого непустого (мерж-функции пропускают пустые). Так поле
                # заполняется из любого источника без потерь и без бложных
                # повторов.
                def src(field):
                    return (data.get(field, ""), site_data.get(field, ""),
                            yandex_data.get(field, ""))

                data["срок_сдачи"]    = site_parser.merge_contains(*src("срок_сдачи"))
                data["наличие_лотов"] = site_parser.merge_contains(*src("наличие_лотов"))
                data["цены"]          = site_parser.merge_prices(*src("цены"))
                data["метро"]         = site_parser.merge_metro(*src("метро"))
                data["этажность"]     = site_parser.merge_floors(*src("этажность"))
                data["ипотека"]       = site_parser.merge_mortgage(*src("ипотека"))
                data["застройщик"]     = site_parser.merge_features(*src("застройщик"))
                data["рассрочка"]      = site_parser.merge_features(*src("рассрочка"))
                data["инфраструктура"] = site_parser.merge_infra(*src("инфраструктура"))
                data["видовые_паркинг"]= site_parser.merge_features(*src("видовые_паркинг"))
                data["статус_дома"]    = site_parser.merge_features(*src("статус_дома"))
                data["акции"]          = site_parser.merge_features(*src("акции"))
                # Оценка Яндекса (стоимость жилья/окупаемость) — в цены отдельным блоком
                invest = yandex_data.get("инвест", "")
                if invest:
                    data["цены"] = (data.get("цены", "") + "\n\n" + invest).strip()

                # Пусто ни в ЦИАН, ни на сайте, ни в Яндексе → явная пометка
                # (не оставляем «просто пусто»). Q/утп не трогаем; K/L/M/N/O/I
                # ещё может дозаполнить Gemini-шаг — он снимет пометку если найдёт.
                for f in ("застройщик", "рассрочка", "ипотека", "наличие_лотов",
                          "этажность", "цены", "срок_сдачи", "инфраструктура",
                          "видовые_паркинг", "метро", "статус_дома", "акции"):
                    data[f] = site_parser.mark_if_empty(data.get(f, ""))

                sheets.upsert_library(ss, data)

                print(f"  OK | застройщик={data['застройщик'] or '?'} | "
                      f"цена={data['цены'] or '?'} | сдача={data['срок_сдачи'] or '?'}")
                ok += 1

            except Exception as e:
                print(f"  ERROR: {e}")
                traceback.print_exc()
                failed.append(name)
                sheets.upsert_raw(ss, name, url, "", "", status="ERROR")

        if i < len(projects):
            browser.random_delay()

    print(f"\n{'='*50}")
    print(f"OK: {ok} | Пропущено: {len(skipped)} | Ошибок: {len(failed)}")
    if skipped:
        print(f"Пропущены: {', '.join(skipped)}")
    if failed:
        print(f"Ошибки: {', '.join(failed)}")


if __name__ == "__main__":
    args = sys.argv[1:]
    filter_arg = None
    limit_arg = None
    resume_arg = False

    i = 0
    while i < len(args):
        if args[i] == "--limit" and i + 1 < len(args):
            limit_arg = int(args[i + 1])
            i += 2
        elif args[i] == "--resume":
            resume_arg = True
            i += 1
        else:
            filter_arg = args[i]
            i += 1

    run(filter_arg, limit_arg, resume_arg)
