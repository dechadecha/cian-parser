"""
Мини HTTP-сервер для управления парсером из Google Apps Script.
Запуск: python server.py  (держать через systemd или nohup)
Порт:   3010

Каждый новый /run ПРИНУДИТЕЛЬНО гасит предыдущий запуск (всю группу
процессов: python + node + chromium), а устаревший поток перестаёт
писать статус — благодаря счётчику поколений (generation).
"""

import os
import re
import json
import signal
import subprocess
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

import config

SECRET      = "serp_trigger_2026"
PORT        = 3010
STATUS_FILE = "/tmp/cian_status.json"

# Паттерны процессов парсера, которые надо гасить при новом запуске.
# (serp/trigger.js НЕ трогаем — это отдельный постоянный сервис)
STRAY_PATTERNS = ["main.py", "fetch_utp.py", "serp/index.js"]

_lock  = threading.Lock()
# proc — текущий запущенный subprocess; gen — поколение запуска
_state = {"proc": None, "gen": 0}


# ── Статус ───────────────────────────────────────────────────
def _write_status(status, command="", progress="", eta="", log_lines=None):
    data = {
        "status":   status,
        "command":  command,
        "progress": progress,
        "eta":      eta,
        "updated":  datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "log":      (log_lines or [])[-30:],
    }
    tmp = STATUS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATUS_FILE)


def _read_status():
    try:
        with open(STATUS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"status": "IDLE", "command": "", "progress": "", "eta": "", "updated": "", "log": []}


def _is_running():
    p = _state["proc"]
    return p is not None and p.poll() is None


# ── Управление процессами ────────────────────────────────────
def _kill_group(proc):
    """Гасит весь process group подпроцесса (python + node + chromium)."""
    if proc is None:
        return
    try:
        pgid = os.getpgid(proc.pid)
        os.killpg(pgid, signal.SIGTERM)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    # ждём до 5 сек мягкого завершения
    for _ in range(50):
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    # не помер — добиваем
    if proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _kill_strays():
    """Подчищаем осиротевшие процессы парсера с прошлых запусков."""
    for pat in STRAY_PATTERNS:
        subprocess.run(["pkill", "-9", "-f", pat], capture_output=True)


def _stop_current():
    """Останавливает текущий запуск целиком."""
    p = _state["proc"]
    if p is not None and p.poll() is None:
        _kill_group(p)
    _kill_strays()
    _state["proc"] = None


# ── Запуск парсера ───────────────────────────────────────────
def _run_parser(cmd, gen, project=None):
    labels = {
        "RUN_FULL":   "Полный сбор",
        "RUN_CIAN":   "Только ЦИАН",
        "RUN_UTP":    "Только УТП",
        "RUN_RESUME": "Докачка",
        "RUN_ONE":    f"Один проект: {project or '?'}",
    }
    command_label = labels.get(cmd, cmd)

    scripts = []
    if cmd == "RUN_RESUME":
        scripts.append(["venv/bin/python3", "-u", "main.py", "--resume"])
    elif cmd == "RUN_ONE" and project:
        scripts.append(["venv/bin/python3", "-u", "main.py", project])
    else:
        if cmd in ("RUN_FULL", "RUN_CIAN"):
            scripts.append(["venv/bin/python3", "-u", "main.py"])
        if cmd in ("RUN_FULL", "RUN_UTP"):
            scripts.append(["venv/bin/python3", "-u", "fetch_utp.py"])

    started    = datetime.now()
    log_lines  = []
    total      = None
    current    = 0
    last_flush = 0.0

    def superseded():
        return gen != _state["gen"]

    _write_status("РАБОТАЕТ", command=command_label, progress="Запускаем...")

    for script in scripts:
        if superseded():
            return

        proc = subprocess.Popen(
            script, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
            cwd=os.path.dirname(os.path.abspath(__file__)),
            start_new_session=True,   # своя process group → можно убить целиком
        )

        with _lock:
            if superseded():
                _kill_group(proc)
                return
            _state["proc"] = proc

        for line in proc.stdout:
            if superseded():
                _kill_group(proc)
                return
            line = line.rstrip()
            if not line:
                continue
            log_lines.append(line)
            if len(log_lines) > 200:
                log_lines = log_lines[-200:]

            m = re.search(r"\[(\d+)/(\d+)\]", line)
            if m:
                current = int(m.group(1))
                total   = int(m.group(2))

            now = time.time()
            if now - last_flush > 8:
                if superseded():
                    return
                progress = f"{current}/{total}" if total else ""
                eta = ""
                if total and current > 0:
                    elapsed = (datetime.now() - started).total_seconds()
                    remaining = int((total - current) * (elapsed / current) / 60)
                    eta = f"~{remaining} мин."
                _write_status("РАБОТАЕТ", command=command_label,
                              progress=progress, eta=eta, log_lines=log_lines)
                last_flush = now

        proc.wait()

    if superseded():
        return

    elapsed = int((datetime.now() - started).total_seconds() / 60)
    _write_status(
        f"ГОТОВО за {elapsed} мин.",
        command=command_label,
        progress=f"{total}/{total}" if total else "ОК",
        log_lines=log_lines,
    )
    with _lock:
        if not superseded():
            _state["proc"] = None


# ── HTTP ─────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):

    def log_message(self, *a):
        pass

    def _send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_secret(self, qs):
        return qs.get("secret", [""])[0] == SECRET

    def do_GET(self):
        parsed = urlparse(self.path)
        qs     = parse_qs(parsed.query)

        if not self._check_secret(qs):
            self._send_json(403, {"error": "forbidden"})
            return

        if parsed.path == "/status":
            data = _read_status()
            data["running"] = _is_running()
            self._send_json(200, data)

        elif parsed.path == "/run":
            cmd = qs.get("cmd", ["RUN_FULL"])[0].upper()
            project = qs.get("project", [""])[0]
            if cmd not in ("RUN_FULL", "RUN_CIAN", "RUN_UTP", "RUN_RESUME", "RUN_ONE"):
                self._send_json(400, {"error": "unknown cmd"})
                return
            if cmd == "RUN_ONE" and not project:
                self._send_json(400, {"error": "RUN_ONE requires &project=..."})
                return

            with _lock:
                was_running = _is_running()
                _state["gen"] += 1
                gen = _state["gen"]
                _stop_current()
                t = threading.Thread(target=_run_parser, args=(cmd, gen, project or None), daemon=True)
                t.start()

            msg = f"Запущен: {cmd}" + (f" [{project}]" if project else "") + (" (предыдущий остановлен)" if was_running else "")
            self._send_json(200, {"ok": True, "message": msg})
            print(f"[{datetime.now():%H:%M:%S}] Команда: {cmd}{' ['+project+']' if project else ''} (gen={gen}, был_запущен={was_running})")

        else:
            self._send_json(404, {"error": "not found"})


def main():
    # стартовая подчистка осиротевших процессов
    _kill_strays()
    _write_status("IDLE", command="—")
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"[{datetime.now():%H:%M:%S}] Сервер запущен на порту {PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
