#!/bin/bash
# =============================================================================
# CIAN Parser — точка запуска
# =============================================================================
# Первый запуск:  bash run.sh --setup
# Полный прогон:  bash run.sh
# Только ЦИАН:    bash run.sh --cian
# Только УТП:     bash run.sh --utp
# 1-2 проекта:    bash run.sh --limit 2
# Один проект:    bash run.sh --project "VERY на Ботанической"
# Фоновый запуск: bash run.sh --bg
# =============================================================================

set -e
cd "$(dirname "$0")"

LOG_DIR="logs"
LOG_FILE="$LOG_DIR/run_$(date +%Y%m%d_%H%M%S).log"
VENV="venv/bin/activate"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; BLUE='\033[0;34m'; NC='\033[0m'
info()    { echo -e "${BLUE}[INFO]${NC}  $*"; }
ok()      { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
error()   { echo -e "${RED}[ERROR]${NC} $*"; }

# ── Парсинг аргументов ─────────────────────────────────────────────────────
MODE="full"
LIMIT=""
PROJECT=""
BACKGROUND=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --setup)   MODE="setup"; shift ;;
        --cian)    MODE="cian"; shift ;;
        --utp)     MODE="utp"; shift ;;
        --bg)      BACKGROUND=true; shift ;;
        --limit)   LIMIT="$2"; shift 2 ;;
        --project) PROJECT="$2"; shift 2 ;;
        *) warn "Неизвестный аргумент: $1"; shift ;;
    esac
done

# ── Фоновый запуск ────────────────────────────────────────────────────────
if $BACKGROUND; then
    mkdir -p "$LOG_DIR"
    info "Запускаем в фоне, лог: $LOG_FILE"
    nohup bash "$0" "${@/--bg/}" >> "$LOG_FILE" 2>&1 &
    echo $! > /tmp/cian_parser.pid
    ok "PID=$! | tail -f $LOG_FILE"
    exit 0
fi

# ── Setup ──────────────────────────────────────────────────────────────────
setup() {
    echo ""
    info "=== Первоначальная настройка ==="

    # Python
    if ! command -v python3 &>/dev/null; then
        error "Python3 не найден. Установи: sudo apt install python3 python3-venv"
        exit 1
    fi
    ok "Python3: $(python3 --version)"

    # Node
    if ! command -v node &>/dev/null; then
        warn "Node.js не найден — УТП-парсер не будет работать"
    else
        ok "Node: $(node --version)"
    fi

    # venv
    if [ ! -d "venv" ]; then
        info "Создаём venv..."
        python3 -m venv venv
    fi
    source "$VENV"

    info "Устанавливаем зависимости..."
    pip install -q playwright playwright-stealth gspread google-auth beautifulsoup4 lxml

    info "Устанавливаем Chromium..."
    playwright install chromium

    # Проверка конфига
    if [ -z "$SPREADSHEET_ID" ] && ! grep -q "SPREADSHEET_ID" .env 2>/dev/null; then
        warn "Не задан SPREADSHEET_ID. Создай .env файл:"
        echo "  SPREADSHEET_ID=1tLQM0hrRBK9PQ3c298wOTu5wDM4rhsN4AHEdg91afx0"
        echo "  SERVICE_ACCOUNT_FILE=service_account.json"
    fi

    if [ ! -f "service_account.json" ]; then
        warn "Нет service_account.json — скопируй ключ сервисного аккаунта"
    fi

    if [ ! -f "proxies.txt" ]; then
        warn "Нет proxies.txt — создай файл с прокси (host:port, по одному на строку)"
    else
        PROXY_COUNT=$(grep -v "^#" proxies.txt | grep -v "^$" | wc -l)
        ok "Прокси загружено: $PROXY_COUNT"
    fi

    ok "=== Setup завершён ==="
}

# ── Загружаем .env если есть ──────────────────────────────────────────────
if [ -f ".env" ]; then
    export $(grep -v "^#" .env | xargs)
fi

# ── Активируем venv ───────────────────────────────────────────────────────
if [ ! -f "$VENV" ]; then
    error "venv не найден. Запусти: bash run.sh --setup"
    exit 1
fi
source "$VENV"

mkdir -p "$LOG_DIR"

# ── Режимы запуска ────────────────────────────────────────────────────────
run_cian() {
    info "--- Парсинг ЦИАН + сайты застройщиков ---"
    ARGS=""
    [ -n "$LIMIT" ]   && ARGS="$ARGS --limit $LIMIT"
    [ -n "$PROJECT" ] && ARGS="$ARGS \"$PROJECT\""
    eval "python -u main.py $ARGS"
}

run_utp() {
    info "--- Сбор УТП из рекламы Яндекса ---"
    if [ -n "$PROJECT" ]; then
        python -u fetch_utp.py "$PROJECT"
    else
        python -u fetch_utp.py
    fi
}

print_status() {
    echo ""
    info "=== Итоговый статус в таблице ==="
    python3 -c "
import sheets, config
ss = sheets.get_spreadsheet()
ws = ss.worksheet(config.SHEET_БИБЛИОТЕКА)
data = ws.get_all_values()
total = len(data) - 1
filled = sum(1 for r in data[1:] if len(r) > 3 and r[3])
with_utp = sum(1 for r in data[1:] if len(r) > 15 and r[15])
empty = [r[0] for r in data[1:] if len(r) <= 3 or not r[3]]
print(f'  Всего строк:      {total}')
print(f'  Заполнено (ЦИАН): {filled}/{total}')
print(f'  С УТП:            {with_utp}/{total}')
if empty:
    print(f'  Без данных:       {chr(10).join(empty[:10])}')
"
}

case "$MODE" in
    setup)
        setup
        ;;
    cian)
        run_cian
        print_status
        ;;
    utp)
        run_utp
        print_status
        ;;
    full)
        START=$(date +%s)
        echo ""
        info "======================================"
        info "  CIAN Parser — полный прогон"
        info "  $(date '+%Y-%m-%d %H:%M:%S')"
        info "======================================"
        echo ""

        run_cian
        echo ""
        run_utp

        END=$(date +%s)
        ELAPSED=$(( (END - START) / 60 ))

        echo ""
        info "======================================"
        ok "  Готово за ${ELAPSED} мин."
        info "======================================"
        print_status
        ;;
esac
