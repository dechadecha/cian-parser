import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime
import config

# Только spreadsheets: таблица открывается по ID (open_by_key), Drive API не нужен.
# drive.readonly убран — при утечке ключа не даёт читать весь Drive сервис-аккаунта.
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
]

# Заголовки Библиотека_данных — порядок важен, VLOOKUP тянет по номеру колонки
LIBRARY_HEADERS = [
    "Проект",                                       # A
    "ЦИАН URL",                                     # B
    "Сайт URL",                                     # C
    "Застройщик",                                   # D
    "Рассрочка",                                    # E
    "Ипотека",                                      # F
    "Наличие лотов в продаже",                      # G
    "Этажность, корпуса, очередь",                  # H
    "Цены, за лот, за кв. метр",                    # I
    "Срок сдачи",                                   # J
    "Инфраструктура, закрытая территория",          # K
    "Видовые характеристики, паркинг и т.п.",       # L
    "Метро, удалённость",                           # M
    "Статус дома — клубный, закрытая территория",   # N
    "Текущие скидки/акции",                         # O
    "УТП в объявлениях",                            # P
    "Комментарии",                                  # Q
    "Источник ЦИАН",                                # R
    "Источник сайт",                                # S
    "Дата обновления",                              # T
]

RAW_HEADERS = ["Проект", "ЦИАН URL", "Сырой текст ЦИАН", "Сырой текст сайта", "Дата парсинга", "Статус парсинга"]


def get_client():
    creds = Credentials.from_service_account_file(config.SERVICE_ACCOUNT_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def get_spreadsheet(spreadsheet_id: str = None):
    client = get_client()
    return client.open_by_key(spreadsheet_id or config.SPREADSHEET_ID)


def read_справочник(ss):
    ws = ss.worksheet(config.SHEET_СПРАВОЧНИК)
    rows = ws.get_all_values()
    projects = []

    def _col(r, idx):
        return r[idx].strip() if len(r) > idx else ""

    for row in rows[1:]:
        name = _col(row, config.COL_ПРОЕКТ)
        cian = _col(row, config.COL_ЦИАН_URL)
        site = _col(row, config.COL_САЙТ_URL)
        yand = _col(row, config.COL_ЯНДЕКС_URL)
        # Нужно имя и хотя бы один рабочий источник (ЦИАН / сайт / Яндекс).
        # Строки где ЦИАН = «auto»/пусто, но есть сайт/Яндекс — тоже берём.
        if not name or not (cian.startswith("http") or site.startswith("http") or yand.startswith("http")):
            continue

        projects.append({
            "проект":           _col(row, config.COL_ПРОЕКТ),
            "циан_url":         _col(row, config.COL_ЦИАН_URL),
            "сайт_url":         _col(row, config.COL_САЙТ_URL),
            "гео":              _col(row, config.COL_ГЕО),
            "примечание":       _col(row, config.COL_ПРИМЕЧАНИЕ),
            "domains_extra":    [d.strip() for d in _col(row, config.COL_DOMAINS_EXTRA).split(",") if d.strip()],
            "campaign_markers": [m.strip() for m in _col(row, config.COL_CAMPAIGN_MARKERS).split(",") if m.strip()],
            "яндекс_url":       _col(row, config.COL_ЯНДЕКС_URL),
        })
    return projects


def ensure_sheet_headers(ss):
    titles = [ws.title for ws in ss.worksheets()]

    if config.SHEET_СЫРЫЕ not in titles:
        ws = ss.add_worksheet(config.SHEET_СЫРЫЕ, rows=1000, cols=10)
        ws.append_row(RAW_HEADERS)

    if config.SHEET_БИБЛИОТЕКА not in titles:
        ws = ss.add_worksheet(config.SHEET_БИБЛИОТЕКА, rows=1000, cols=25)
        ws.append_row(LIBRARY_HEADERS)
    else:
        # Обновляем заголовки если структура изменилась
        ws = ss.worksheet(config.SHEET_БИБЛИОТЕКА)
        current = ws.row_values(1)
        if current != LIBRARY_HEADERS:
            ws.update("A1", [LIBRARY_HEADERS])
            print("  Заголовки Библиотека_данных обновлены")


def _library_row(data: dict, now: str) -> list:
    return [
        data.get("проект", ""),
        data.get("циан_url", ""),
        data.get("сайт_url", ""),
        data.get("застройщик", ""),
        data.get("рассрочка", ""),
        data.get("ипотека", ""),
        data.get("наличие_лотов", ""),
        data.get("этажность", ""),
        data.get("цены", ""),
        data.get("срок_сдачи", ""),
        data.get("инфраструктура", ""),
        data.get("видовые_паркинг", ""),
        data.get("метро", ""),
        data.get("статус_дома", ""),
        data.get("акции", ""),
        data.get("утп", ""),
        data.get("комментарии", ""),
        data.get("циан_url", ""),   # Источник ЦИАН
        data.get("сайт_url", ""),   # Источник сайт
        now,
    ]


def upsert_raw(ss, project_name: str, циан_url: str, raw_cian: str, raw_site: str = "", status: str = ""):
    ws = ss.worksheet(config.SHEET_СЫРЫЕ)
    data = ws.get_all_values()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    row_data = [project_name, циан_url, raw_cian, raw_site, now, status]
    for i, row in enumerate(data[1:], start=2):
        if row and row[0] == project_name:
            ws.update(f"A{i}:F{i}", [row_data])
            return
    ws.append_row(row_data)


def read_raw_statuses(ss) -> dict:
    """Возвращает {имя_проекта: статус} из Сырые_данные колонка F."""
    ws = ss.worksheet(config.SHEET_СЫРЫЕ)
    data = ws.get_all_values()
    result = {}
    for row in data[1:]:
        if row and row[0]:
            result[row[0]] = row[5].strip() if len(row) > 5 else ""
    return result


def upsert_library(ss, row_data: dict):
    ws = ss.worksheet(config.SHEET_БИБЛИОТЕКА)
    data = ws.get_all_values()
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    project_name = row_data.get("проект", "")
    values = _library_row(row_data, now)

    end_col = chr(ord("A") + len(LIBRARY_HEADERS) - 1)  # "T"
    for i, row in enumerate(data[1:], start=2):
        if row and row[0] == project_name:
            ws.update(f"A{i}:{end_col}{i}", [values])
            return
    ws.append_row(values)
