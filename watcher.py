"""
Демон-наблюдатель: читает лист _control каждые 30 сек.
Если видит команду RUN — запускает парсер и пишет прогресс в _status.
Запуск: python watcher.py  (держать в фоне через systemd или nohup)
"""

import subprocess
import sys
import os
import time
from datetime import datetime

import gspread
from google.oauth2.service_account import Credentials
import config

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

SHEET_CONTROL = "_control"
SHEET_STATUS  = "_status"
POLL_INTERVAL = 30  # секунд


def get_client():
    creds = Credentials.from_service_account_file(config.SERVICE_ACCOUNT_FILE, scopes=SCOPES)
    return gspread.authorize(creds)


def ensure_sheets(ss):
    titles = {ws.title for ws in ss.worksheets()}
    if SHEET_CONTROL not in titles:
        ws = ss.add_worksheet(SHEET_CONTROL, rows=10, cols=3)
        ws.update([["command", "set_at", "set_by"], ["IDLE", "", ""]])
    if SHEET_STATUS not in titles:
        ws = ss.add_worksheet(SHEET_STATUS, rows=50, cols=2)
        ws.update([
            ["Статус", "IDLE"],
            ["Команда", ""],
            ["Запущен", ""],
            ["Прогресс", ""],
            ["Осталось ~", ""],
            ["Обновлено", ""],
            ["", ""],
            ["Лог", ""],
        ])


def write_status(ss, status: str, progress: str = "", eta: str = "", log_lines: list = None, command: str = ""):
    ws = ss.worksheet(SHEET_STATUS)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    rows = [
        ["Статус",    status],
        ["Команда",   command],
        ["Запущен",   ""],
        ["Прогресс",  progress],
        ["Осталось ~",eta],
        ["Обновлено", now],
        ["", ""],
        ["Лог", ""],
    ]
    if log_lines:
        for line in log_lines[-20:]:
            rows.append(["", line])
    ws.update(rows, "A1")


def set_control_idle(ss):
    ws = ss.worksheet(SHEET_CONTROL)
    ws.update([["IDLE", datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ""]], "A2")


def read_command(ss) -> tuple[str, str]:
    ws = ss.worksheet(SHEET_CONTROL)
    vals = ws.get_all_values()
    if len(vals) < 2:
        return "IDLE", ""
    row = vals[1]
    cmd = row[0].strip().upper() if row else "IDLE"
    arg = row[2].strip() if len(row) > 2 else ""
    return cmd, arg


def run_parser(ss, cmd: str, arg: str):
    """Запускает main.py (и fetch_utp.py для FULL), пишет прогресс в _status."""
    started = datetime.now()
    log_lines = []
    command_label = {"RUN_FULL": "Полный сбор", "RUN_CIAN": "Только ЦИАН", "RUN_UTP": "Только УТП"}.get(cmd, cmd)

    def flush_status(progress="", eta=""):
        try:
            write_status(ss, "РАБОТАЕТ", progress=progress, eta=eta,
                         log_lines=log_lines, command=command_label)
        except Exception:
            pass

    scripts = []
    if cmd in ("RUN_FULL", "RUN_CIAN"):
        scripts.append(["python", "-u", "main.py"] + ([arg] if arg else []))
    if cmd in ("RUN_FULL", "RUN_UTP"):
        scripts.append(["python", "-u", "fetch_utp.py"] + ([arg] if arg else []))

    flush_status("Запускаем...")

    total_projects = None
    current = 0
    last_flush = time.time()

    for script in scripts:
        proc = subprocess.Popen(
            script,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=os.path.dirname(__file__),
        )

        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            log_lines.append(line)
            if len(log_lines) > 100:
                log_lines = log_lines[-100:]

            # Парсим прогресс из строк вида "[18/34] Название"
            import re
            m = re.search(r"\[(\d+)/(\d+)\]", line)
            if m:
                current = int(m.group(1))
                total_projects = int(m.group(2))

            # Обновляем статус не чаще раза в 10 сек
            if time.time() - last_flush > 10:
                progress = f"{current}/{total_projects}" if total_projects else ""
                if total_projects and current > 0:
                    elapsed = (datetime.now() - started).total_seconds()
                    per_proj = elapsed / current
                    remaining = int((total_projects - current) * per_proj / 60)
                    eta = f"~{remaining} мин."
                else:
                    eta = ""
                flush_status(progress, eta)
                last_flush = time.time()

        proc.wait()

    # Финальный статус
    elapsed_min = int((datetime.now() - started).total_seconds() / 60)
    write_status(ss, f"ГОТОВО за {elapsed_min} мин.",
                 progress=f"{total_projects}/{total_projects}" if total_projects else "ОК",
                 eta="", log_lines=log_lines, command=command_label)


def main():
    print(f"[{datetime.now():%H:%M:%S}] Watcher запущен. Интервал: {POLL_INTERVAL}с")
    client = get_client()
    ss = client.open_by_key(config.SPREADSHEET_ID)
    ensure_sheets(ss)
    write_status(ss, "IDLE", command="—")

    while True:
        try:
            cmd, arg = read_command(ss)
            if cmd != "IDLE":
                print(f"[{datetime.now():%H:%M:%S}] Команда: {cmd} arg={arg!r}")
                set_control_idle(ss)
                run_parser(ss, cmd, arg)
                print(f"[{datetime.now():%H:%M:%S}] Готово.")
        except Exception as e:
            print(f"[{datetime.now():%H:%M:%S}] Ошибка: {e}")
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()
