"""
Собирает УТП из рекламной выдачи Яндекса через serp/index.js.

Шаги:
  1. Читает проекты из Справочник_проектов
  2. Создаёт/обновляет вкладку search_phrases в нашей таблице
  3. Запускает serp/index.js → данные попадают в _ads_raw нашей таблицы
  4. Читает _ads_raw, сопоставляет с проектами, пишет УТП в Библиотека_данных
"""

import subprocess
import sys
import re
import os
from datetime import datetime

import gspread
from google.oauth2.service_account import Credentials

import config

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

SERP_SCRIPT = "/home/kerto/serp/index.js"
GEO = "Москва"
GEO_ID = "213"

SHEET_PHRASES = "search_phrases"
SHEET_ADS_RAW = "_ads_raw"


def get_client():
    creds = Credentials.from_service_account_file(config.SERVICE_ACCOUNT_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def make_query(project_name: str) -> str:
    """Формирует поисковый запрос: добавляет 'ЖК' если его нет в названии."""
    if re.search(r"\bжк\b", project_name, re.IGNORECASE):
        return project_name
    return f"ЖК {project_name}"


def ensure_search_phrases(ss, projects: list[dict]):
    """Создаёт/перезаписывает вкладку search_phrases."""
    titles = [ws.title for ws in ss.worksheets()]
    if SHEET_PHRASES not in titles:
        ws = ss.add_worksheet(SHEET_PHRASES, rows=200, cols=5)
    else:
        ws = ss.worksheet(SHEET_PHRASES)
        ws.clear()

    rows = [["query", "geo", "geo_id"]]
    for p in projects:
        if not p["циан_url"].startswith("http"):
            continue
        rows.append([make_query(p["проект"]), GEO, GEO_ID])

    ws.update(rows, "A1")
    print(f"  search_phrases: {len(rows)-1} запросов")
    return ws


def run_serp_parser():
    """Запускает serp/index.js с нашим spreadsheet ID."""
    print("  Запускаем SERP-парсер...")
    result = subprocess.run(
        ["node", SERP_SCRIPT, f"--spreadsheet={config.SPREADSHEET_ID}"],
        capture_output=True, text=True, timeout=600
    )
    if result.returncode != 0:
        print(f"  SERP stderr: {result.stderr[:500]}")
    else:
        lines = result.stdout.strip().split("\n")
        for line in lines[-5:]:
            print(f"  serp: {line}")
    return result.returncode == 0


def read_ads_raw(ss) -> list[dict]:
    """Читает _ads_raw и возвращает список объявлений."""
    titles = [ws.title for ws in ss.worksheets()]
    if SHEET_ADS_RAW not in titles:
        print("  _ads_raw не найден")
        return []
    ws = ss.worksheet(SHEET_ADS_RAW)
    rows = ws.get_all_values()
    if len(rows) < 2:
        return []
    headers = rows[0]
    return [dict(zip(headers, row)) for row in rows[1:]]


def _extract_domain(url: str) -> str:
    try:
        from urllib.parse import urlparse
        return urlparse(url).hostname.replace("www.", "") if url else ""
    except Exception:
        return ""


def _name_keywords(project_name: str) -> list[str]:
    """Значимые слова названия проекта (длиннее 2 букв, без 'ЖК')."""
    clean = re.sub(r"\bжк\b", "", project_name, flags=re.IGNORECASE).strip()
    return [w.lower() for w in re.split(r"\s+", clean) if len(w) > 2]


def _is_our_ad(ad: dict, project: dict) -> bool:
    """
    Определяет принадлежит ли объявление нашему проекту.
    Приоритет проверок:
      1. campaign_markers — маркеры в redirect_url (самый точный)
      2. domains_extra    — доп. домены из справочника
      3. сайт_url         — основной домен сайта
      4. название проекта в title/snippet (fallback)
    """
    redirect_url = ad.get("redirect_url", "").lower()
    ad_domain = ad.get("domain", "").replace("www.", "").lower()

    # 1. Campaign markers — ищем в redirect_url
    for marker in project.get("campaign_markers", []):
        if marker and marker.lower() in redirect_url:
            return True

    # 2. Domains extra — доп. домены (лендинги, маркизы конкретного проекта)
    for extra in project.get("domains_extra", []):
        if not extra:
            continue
        extra_clean = extra.replace("www.", "").split("/")[0].lower()
        if extra_clean in ad_domain or extra_clean in redirect_url:
            return True

    # 3. Основной сайт
    site_domain = _extract_domain(project.get("сайт_url", "")).lower()
    if site_domain and site_domain in ad_domain:
        return True

    return False


def build_utp_for_project(project: dict, ads: list[dict]) -> str:
    """
    Собирает УТП из объявлений относящихся к нашему проекту.
    """
    project_name = project.get("проект", "")
    query = make_query(project_name)
    project_ads = [a for a in ads if a.get("query", "") == query]

    if not project_ads:
        return ""

    relevant = [ad for ad in project_ads if _is_our_ad(ad, project)]

    if not relevant:
        return ""

    parts = []
    for ad in relevant[:1]:
        title = ad.get("title", "").strip()
        snippet = ad.get("snippet", "").strip()
        clarifications = ad.get("clarifications", "").strip()
        sitelinks = ad.get("sitelinks", "").strip()

        lines = []
        if title:
            lines.append(f"Заголовок: {title}")
        if snippet:
            lines.append(f"Текст: {snippet}")
        if clarifications:
            lines.append(f"Уточнения: {clarifications}")
        if sitelinks:
            lines.append(f"Быстрые ссылки: {sitelinks}")
        if lines:
            parts.append("\n".join(lines))

    return "\n\n".join(parts)


def update_utp_batch(ss, utp_map: dict):
    """Обновляет колонку УТП (P) для всех проектов за один проход."""
    ws = ss.worksheet(config.SHEET_БИБЛИОТЕКА)
    data = ws.get_all_values()
    # Строим индекс имя → номер строки
    name_to_row = {row[0]: i + 2 for i, row in enumerate(data[1:]) if row}
    for name, utp in utp_map.items():
        if name in name_to_row:
            ws.update([[utp]], f"P{name_to_row[name]}")
        else:
            print(f"  Проект '{name}' не найден в Библиотека_данных")


def run(filter_name: str = None):
    print("Подключаемся к Google Sheets...")
    ss = get_client().open_by_key(config.SPREADSHEET_ID)

    # Читаем проекты
    from sheets import read_справочник
    projects = read_справочник(ss)
    if filter_name:
        projects = [p for p in projects if filter_name.lower() in p["проект"].lower()]
    projects = [p for p in projects if p["циан_url"].startswith("http")]
    print(f"Проектов: {len(projects)}")

    # Создаём search_phrases
    ensure_search_phrases(ss, projects)

    # Запускаем SERP-парсер
    ok = run_serp_parser()
    if not ok:
        print("  SERP-парсер завершился с ошибкой, но продолжаем...")

    # Читаем _ads_raw
    ads = read_ads_raw(ss)
    print(f"  Получено объявлений: {len(ads)}")

    # Собираем УТП для всех проектов
    utp_map = {}
    updated = 0
    for proj in projects:
        name = proj["проект"]
        utp = build_utp_for_project(proj, ads)
        if utp:
            utp_map[name] = utp
            print(f"  {name}: УТП готово ({len(utp)} симв.)")
            updated += 1
        else:
            print(f"  {name}: объявлений не найдено")

    # Пишем всё за один проход
    print(f"\nЗаписываем {updated} УТП в таблицу...")
    update_utp_batch(ss, utp_map)
    print(f"Готово: УТП обновлено для {updated}/{len(projects)} проектов")


if __name__ == "__main__":
    filter_arg = sys.argv[1] if len(sys.argv) > 1 else None
    run(filter_arg)
