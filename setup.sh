#!/usr/bin/env bash
#
# Быстрое развёртывание парсера на новом хосте (Ubuntu/Debian).
#
#   git clone <repo> && cd cian_parser
#   cp .env.example .env      # при необходимости заполнить
#   # положить рядом: service_account.json  и  proxies.txt
#   ./setup.sh
#
# Скрипт НЕ трогает Google Apps Script — его нужно настроить вручную
# (см. README, раздел «Развёртывание»).

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

say() { printf '\n\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\n\033[1;33m[!]\033[0m %s\n' "$*"; }

# ── 1. Python venv + зависимости ─────────────────────────────
if ! command -v python3 >/dev/null; then
  echo "Нужен python3 (sudo apt install python3 python3-venv python3-pip)"; exit 1
fi

say "Создаю venv и ставлю зависимости..."
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt

say "Ставлю браузер Playwright (chromium)..."
./venv/bin/playwright install chromium || warn "playwright install упал — возможно нужны системные пакеты: sudo ./venv/bin/playwright install-deps chromium"

# ── 2. Конфиг и секреты ──────────────────────────────────────
if [ ! -f .env ]; then
  cp .env.example .env
  warn ".env создан из шаблона — проверь значения (SERVER_SECRET, LLM_WEBAPP_URL и т.д.)"
fi

MISSING=0
[ -f service_account.json ] || { warn "НЕТ service_account.json — положи ключ сервис-аккаунта Google рядом"; MISSING=1; }
[ -f proxies.txt ]         || { warn "НЕТ proxies.txt — положи список прокси (host:port:user:pass построчно)"; MISSING=1; }
chmod 600 .env service_account.json proxies.txt 2>/dev/null || true

# ── 3. systemd-юнит (автозапуск сервера после ребута) ────────
say "Генерирую systemd-юнит deploy/cian-parser.service..."
mkdir -p deploy
cat > deploy/cian-parser.service <<UNIT
[Unit]
Description=CIAN parser control server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$(whoami)
WorkingDirectory=$PROJECT_DIR
ExecStart=$PROJECT_DIR/venv/bin/python3 $PROJECT_DIR/server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

say "Готово. Дальше:"
echo "  1) Заполни .env  (nano .env)"
[ "$MISSING" = 1 ] && echo "  2) Положи недостающие service_account.json / proxies.txt"
cat <<NEXT
  3) Установи и запусти сервер как сервис:
       sudo cp deploy/cian-parser.service /etc/systemd/system/
       sudo systemctl daemon-reload
       sudo systemctl enable --now cian-parser
       systemctl status cian-parser
  4) (снаружи) настрой nginx + TLS на свой домен → proxy_pass http://127.0.0.1:${SERVER_PORT:-3010}
  5) Apps Script настраивается вручную — см. README, раздел «Развёртывание».
NEXT
