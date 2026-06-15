import os
from dotenv import load_dotenv

load_dotenv()

SPREADSHEET_ID = os.getenv("SPREADSHEET_ID")
SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE", "service_account.json")

SHEET_СПРАВОЧНИК = "Справочник_проектов"
SHEET_СЫРЫЕ = "Сырые_данные"
SHEET_БИБЛИОТЕКА = "Библиотека_данных"

# Колонки Справочник_проектов (0-based)
COL_ПРОЕКТ = 0          # A
COL_ЦИАН_URL = 1        # B
COL_САЙТ_URL = 2        # C
COL_ГЕО = 3             # D
COL_ПРИМЕЧАНИЕ = 4      # E
COL_DOMAINS_EXTRA = 5   # F — доп. домены через запятую (mrqz.me/abc, лендинг)
COL_CAMPAIGN_MARKERS = 6  # G — уникальные маркеры из UTM/redirect_url через запятую
COL_ЯНДЕКС_URL = 7        # H — URL на Яндекс Недвижимость

# Задержки между запросами (секунды)
DELAY_MIN = 4
DELAY_MAX = 9
