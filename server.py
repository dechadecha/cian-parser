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
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse, parse_qs

import config

# Конфиг из env (config.py уже вызвал load_dotenv). Фолбэки — текущие рабочие
# значения, чтобы существующий Apps Script продолжал работать без изменений.
# Для переноса на новый хост достаточно задать эти переменные в .env.
# Секрет ТОЛЬКО из env (.env) — в коде не хранится. Пустой секрет = все
# запросы получают 403 (safe-fail на ненастроенном хосте).
SECRET      = os.getenv("SERVER_SECRET", "")
# LEGACY_SECRET — для безостановочной ротации: на время миграции задай в .env
# старый секрет, после перевода всех клиентов — убери.
LEGACY_SECRET = os.getenv("LEGACY_SECRET", "")
_ACCEPTED_SECRETS = {s for s in (SECRET, LEGACY_SECRET) if s}
# Секрет для POST в LLM Web App (тело запроса). Старое имя оставлено как fallback.
LLM_SECRET = os.getenv("LLM_SECRET", os.getenv("HAIKU_SECRET", SECRET))
PORT        = int(os.getenv("SERVER_PORT", "3010"))
STATUS_FILE = os.getenv("STATUS_FILE", "/tmp/cian_status.json")
LLM_BATCH_SIZE = int(os.getenv("LLM_BATCH_SIZE", "20"))
LLM_WEBAPP_URL = os.getenv(
    "LLM_WEBAPP_URL",
    os.getenv("HAIKU_WEBAPP_URL", ""),
)

# Паттерны процессов парсера, которые надо гасить при новом запуске.
# (serp/trigger.js НЕ трогаем — это отдельный постоянный сервис)
STRAY_PATTERNS = ["main.py", "fetch_utp.py", "serp/index.js"]

_lock  = threading.Lock()
# proc — текущий запущенный subprocess; gen — поколение запуска
_state = {"proc": None, "gen": 0}

# Rate-limit на /run: не больше RATE_LIMIT_MAX запросов за RATE_LIMIT_WINDOW сек с одного IP.
RATE_LIMIT_WINDOW = 60
RATE_LIMIT_MAX    = 5
_rate_lock  = threading.Lock()
_rate_hits  = {}  # ip -> [timestamps]


def _rate_limited(ip: str) -> bool:
    now = time.time()
    with _rate_lock:
        hits = [t for t in _rate_hits.get(ip, []) if now - t < RATE_LIMIT_WINDOW]
        hits.append(now)
        _rate_hits[ip] = hits
        return len(hits) > RATE_LIMIT_MAX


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


# ── LLM: разбор сырых текстов сайтов через Apps Script Web App ─
def _run_llm_step(gen, cmd, command_label, log_lines, started, spreadsheet_id=None):
    """Вызывает LLM Web App батчами, пока не обработаны все проекты."""
    import gspread
    from google.oauth2.service_account import Credentials

    _write_status("РАБОТАЕТ", command=command_label,
                  progress="ИИ: читаем сырые тексты...", log_lines=log_lines)
    log_lines.append("[2/4] Разбор сайтов через Gemini...")

    try:
        if not LLM_WEBAPP_URL:
            raise RuntimeError("LLM_WEBAPP_URL не задан в .env")
        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        creds = Credentials.from_service_account_file(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "service_account.json"),
            scopes=scopes,
        )
        client = gspread.authorize(creds)
        import config as _cfg
        ss = client.open_by_key(spreadsheet_id or _cfg.SPREADSHEET_ID)

        # Апарт-детект: в Справочнике «Примечание» (E) содержит «апарт» или «отель».
        # Для таких проектов Gemini тянет с сайта расширенный набор (застройщик/УК/
        # номера/этажность/цены/срок/доходность/локация) — у апарт-отелей ЦИАН обычно нет.
        apart_set = set()
        try:
            _dir_rows = ss.worksheet(_cfg.SHEET_СПРАВОЧНИК).get_all_values()
            for _dr in _dir_rows[1:]:
                _nm = _dr[_cfg.COL_ПРОЕКТ].strip() if len(_dr) > _cfg.COL_ПРОЕКТ else ""
                _pr = _dr[_cfg.COL_ПРИМЕЧАНИЕ].lower() if len(_dr) > _cfg.COL_ПРИМЕЧАНИЕ else ""
                if _nm and ("апарт" in _pr or "отель" in _pr):
                    apart_set.add(_nm)
        except Exception as _e:
            log_lines.append(f"  (апарт-детект: Справочник не прочитан: {str(_e)[:80]})")
        if apart_set:
            log_lines.append(f"  Апарт-режим: {len(apart_set)} проектов")

        # Читаем Сырые_данные: name=col A, raw_site=col D
        ws_raw = ss.worksheet(_cfg.SHEET_СЫРЫЕ)
        rows = ws_raw.get_all_values()
        projects = []
        for row in rows[1:]:
            name = row[0].strip() if len(row) > 0 else ""
            raw_site = row[3].strip() if len(row) > 3 else ""
            if name and raw_site:
                projects.append({"name": name, "raw_site": raw_site, "apart": name in apart_set})

        if not projects:
            log_lines.append("  Нет сырых текстов для ИИ-разбора — пропускаем")
            return

        log_lines.append(f"  Gemini: {len(projects)} проектов с текстом сайта")

        # Читаем Библиотека_данных для upsert
        ws_lib = ss.worksheet(_cfg.SHEET_БИБЛИОТЕКА)
        lib_data = ws_lib.get_all_values()

        # Индекс строк Библиотека_данных: name -> row_number (1-based)
        lib_index = {}
        for i, row in enumerate(lib_data[1:], start=2):
            if row and row[0]:
                lib_index[row[0]] = i

        # Для RUN_RESUME — пропускаем проекты где статус (col N, idx 13) заполнен
        # РЕАЛЬНЫМИ данными; пометку «данные не найдены» считаем «не готово»,
        # чтобы апарты и пустышки перепрогонялись при докачке.
        import site_parser as _sp0
        resume_mode = cmd == "RUN_RESUME"
        if resume_mode:
            def _done(p):
                ri = lib_index.get(p["name"])
                if not ri:
                    return False
                row = lib_data[ri - 1]
                return bool(_sp0.strip_placeholder(row[13].strip())) if len(row) > 13 else False
            projects = [p for p in projects if not _done(p)]
            log_lines.append(f"  Gemini resume: {len(projects)} проектов без статуса")

        processed_total = 0
        remaining = len(projects)
        offset = 0
        usage_in, usage_out = 0, 0  # реальный расход токенов Gemini за прогон

        while remaining > 0:
            if gen != _state["gen"]:
                return

            batch = projects[offset:offset + LLM_BATCH_SIZE]
            payload = json.dumps({
                "secret": LLM_SECRET,
                "projects": batch,
            }).encode("utf-8")

            req = urllib.request.Request(
                LLM_WEBAPP_URL,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=360) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            results = result.get("results", [])
            if not results:
                raise RuntimeError("LLM Web App вернул пустой батч")
            processed_total += len(results)
            offset += len(results)
            remaining = max(0, len(projects) - offset)
            u = result.get("usage") or {}
            usage_in  += u.get("input", 0)
            usage_out += u.get("output", 0)

            # Батчевый апдейт: МЕРЖИМ с тем, что уже собрали ЦИАН+сайт+Яндекс
            # (раньше перезаписывали — данные main.py терялись)
            import site_parser as _sp
            batch_updates = []
            for r in results:
                name = r.get("name", "")
                row_i = lib_index.get(name)
                if not row_i:
                    continue
                cur_row = lib_data[row_i - 1] if row_i - 1 < len(lib_data) else []
                def _cur(idx):
                    v = cur_row[idx].strip() if len(cur_row) > idx else ""
                    return _sp.strip_placeholder(v)   # пометку «не найдено» — как пусто

                is_apart = name in apart_set

                # Отделка идёт в L к видовым (Q — ручные комментарии, НЕ трогаем)
                отделка_haiku = r.get("отделка", "")
                if отделка_haiku:
                    отделка_haiku = "Отделка: " + отделка_haiku
                видовые_haiku = " | ".join(filter(None, [
                    r.get("видовые",""), r.get("технические",""),
                    r.get("паркинг",""), отделка_haiku,
                ]))
                # ЦИАН/сайт/Яндекс (уже в ячейке) — база, Gemini добирает уникальное;
                # если и после Gemini пусто → пометка «не найдено».
                инфра   = _sp.mark_if_empty(_sp.merge_infra(_cur(10), r.get("инфраструктура","")))    # K
                видовые = _sp.mark_if_empty(_sp.merge_features(_cur(11), видовые_haiku))               # L
                статус  = _sp.mark_if_empty(_sp.merge_features(_cur(13), r.get("статус","")))         # N
                акции   = _sp.mark_if_empty(_sp.merge_features(_cur(14), r.get("акции","")))          # O

                # M: у ЖК — метро; у апарта — локация (до моря/склона/центра)
                if is_apart:
                    _loc = r.get("локация", "").strip()
                    _bm = _cur(12)
                    метро = _sp.mark_if_empty((_bm + ("; " if _bm and _loc else "") + _loc).strip())
                else:
                    метро = _sp.mark_if_empty(_sp.merge_metro(_cur(12), r.get("метро","")))

                batch_updates.append({"range": f"K{row_i}:K{row_i}", "values": [[инфра]]})
                batch_updates.append({"range": f"L{row_i}:L{row_i}", "values": [[видовые]]})
                batch_updates.append({"range": f"M{row_i}:M{row_i}", "values": [[метро]]})
                batch_updates.append({"range": f"N{row_i}:N{row_i}", "values": [[статус]]})
                batch_updates.append({"range": f"O{row_i}:O{row_i}", "values": [[акции]]})

                if is_apart:
                    # Апарт: заполняем «ЦИАН-поля» из сайта (у апарт-отелей ЦИАН нет)
                    dev = r.get("застройщик", "").strip() or _cur(3)
                    uk  = r.get("ук", "").strip()
                    if uk and "УК" not in dev:
                        dev = (dev + ("\n" if dev else "") + "УК: " + uk).strip()
                    лоты = r.get("лоты", "").strip() or _cur(6)          # G — номера/юниты
                    эт   = r.get("этажность", "").strip() or _cur(7)     # H
                    срок = r.get("срок", "").strip() or _cur(9)          # J
                    batch_updates.append({"range": f"D{row_i}:D{row_i}", "values": [[_sp.mark_if_empty(dev)]]})
                    batch_updates.append({"range": f"G{row_i}:G{row_i}", "values": [[_sp.mark_if_empty(лоты)]]})
                    batch_updates.append({"range": f"H{row_i}:H{row_i}", "values": [[_sp.mark_if_empty(эт)]]})
                    batch_updates.append({"range": f"J{row_i}:J{row_i}", "values": [[_sp.mark_if_empty(срок)]]})
                    # I: цены + тип апартов + доходность (старый блок «Доходность:» срезаем)
                    цены_base = re.sub(r"\n*Доходность:.*$", "", _cur(8), flags=re.DOTALL).rstrip()
                    цены_base = цены_base or r.get("цена", "").strip()
                    тип = r.get("тип", "").strip()
                    дох = r.get("доходность", "").strip()
                    parts = [p for p in [цены_base, тип, ("Доходность: " + дох) if дох else ""] if p]
                    if parts:
                        batch_updates.append({"range": f"I{row_i}:I{row_i}", "values": [["\n\n".join(parts)]]})
                else:
                    # ЖК: планировки → I (Цены) через пустую строку от цен;
                    # старый блок «Планировки: …» срезаем, чтобы не копился при перепрогонах
                    планировки_haiku = r.get("планировки", "")
                    if планировки_haiku:
                        цены_cur = re.sub(r"\n*Планировки:.*$", "", _cur(8), flags=re.DOTALL).rstrip()
                        цены = (цены_cur + "\n\nПланировки: " + планировки_haiku).strip()
                        batch_updates.append({"range": f"I{row_i}:I{row_i}", "values": [[цены]]})

            if batch_updates:
                ws_lib.batch_update(batch_updates)

            msg = f"  Gemini: разобрано {processed_total}/{len(projects)}, осталось {remaining}"
            log_lines.append(msg)
            _write_status("РАБОТАЕТ", command=command_label,
                          progress=f"Gemini {processed_total}/{len(projects)}",
                          log_lines=log_lines)
            time.sleep(1)

        log_lines.append(
            f"  ИИ-разбор готов: {processed_total} проектов | "
            f"токены: in={usage_in:,} out={usage_out:,}"
        )

    except Exception as e:
        log_lines.append(f"  Gemini ERROR: {e}")
        print(f"[Gemini] ERROR: {e}")


# ── Запуск парсера ───────────────────────────────────────────
def _run_parser(cmd, gen, project=None, limit=None, spreadsheet_id=None):
    labels = {
        "RUN_FULL":   "Полный сбор",
        "RUN_CIAN":   "Только ЦИАН",
        "RUN_UTP":    "Только УТП",
        "RUN_RESUME": "Докачка",
        "RUN_ONE":    f"Один проект: {project or '?'}",
    }
    command_label = labels.get(cmd, cmd)
    if limit:
        command_label += f" [лимит {limit}]"

    run_haiku = cmd in ("RUN_FULL", "RUN_RESUME")

    limit_args = ["--limit", str(limit)] if limit else []

    scripts = []
    if cmd == "RUN_RESUME":
        scripts.append(["venv/bin/python3", "-u", "main.py", "--resume"] + limit_args)
    elif cmd == "RUN_ONE" and project:
        scripts.append(["venv/bin/python3", "-u", "main.py", project])
    else:
        if cmd in ("RUN_FULL", "RUN_CIAN"):
            scripts.append(["venv/bin/python3", "-u", "main.py"] + limit_args)
        # УТП через Яндекс Директ отключено — Яндекс убрал объявления на /search/direct (bids пуст).
        # Функционал оставлен в fetch_utp.py, RUN_UTP можно вызвать вручную при необходимости.
        if cmd == "RUN_UTP":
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

        # ID таблицы приходит из запроса (Apps Script шлёт свой ss.getId()).
        # Пробрасываем в подпроцесс через env — config.py его подхватит.
        proc_env = dict(os.environ)
        if spreadsheet_id:
            proc_env["SPREADSHEET_ID"] = spreadsheet_id

        proc = subprocess.Popen(
            script, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
            cwd=os.path.dirname(os.path.abspath(__file__)),
            start_new_session=True,   # своя process group → можно убить целиком
            env=proc_env,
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

        # После main.py → запускаем Gemini-разбор сайтов (только RUN_FULL)
        if run_haiku and script[2] == "main.py" and not superseded():
            _run_llm_step(gen, cmd, command_label, log_lines, started, spreadsheet_id)
            if superseded():
                return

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
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, code, text):
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _public_status(self):
        data = _read_status()
        command = str(data.get("command") or "—")
        if command.startswith("Один проект"):
            command = "Один проект"
        return {
            "service": "online",
            "parser": "running" if _is_running() else "idle",
            "status": data.get("status") or "IDLE",
            "command": command,
            "progress": data.get("progress") or "—",
            "eta": data.get("eta") or "—",
            "updated": data.get("updated") or "—",
        }

    def _check_secret(self, qs):
        return self.headers.get("X-Auth-Secret", "") in _ACCEPTED_SECRETS

    def do_GET(self):
        parsed = urlparse(self.path)
        qs     = parse_qs(parsed.query)

        if parsed.path == "/":
            self._send_html(200, """<!doctype html>
<meta charset="utf-8">
<title>Статус парсера</title>
<pre id="status">Загрузка...</pre>
<script>
async function refreshStatus() {
  try {
    const r = await fetch('/public-status', {cache: 'no-store'});
    const s = await r.json();
    document.getElementById('status').textContent = [
      'Сервис: ' + s.service,
      'Парсер: ' + s.parser,
      'Статус: ' + s.status,
      'Команда: ' + s.command,
      'Прогресс: ' + s.progress,
      'Осталось: ' + s.eta,
      'Обновлено: ' + s.updated
    ].join('\\n');
  } catch (e) {
    document.getElementById('status').textContent = 'Сервис недоступен: ' + e;
  }
}
refreshStatus();
setInterval(refreshStatus, 2000);
</script>""")
            return

        if parsed.path == "/public-status":
            self._send_json(200, self._public_status())
            return

        if not self._check_secret(qs):
            self._send_json(403, {"error": "forbidden"})
            return

        if parsed.path == "/status":
            data = _read_status()
            data["running"] = _is_running()
            self._send_json(200, data)

        elif parsed.path == "/run":
            # За nginx client_address всегда 127.0.0.1 → все клиенты делили бы
            # одно ведро. Берём реальный IP из X-Real-IP (nginx выставляет его
            # авторитетно; порт слушает только localhost, спуфить некому).
            client_ip = self.headers.get("X-Real-IP") or self.client_address[0]
            if _rate_limited(client_ip):
                self._send_json(429, {"error": "rate limited", "message": f"Не больше {RATE_LIMIT_MAX} запросов в {RATE_LIMIT_WINDOW}с"})
                return

            cmd = qs.get("cmd", ["RUN_FULL"])[0].upper()
            project = qs.get("project", [""])[0]
            limit_str = qs.get("limit", [""])[0]
            limit = int(limit_str) if limit_str.isdigit() else None

            # ID таблицы приходит от Apps Script (ss.getId()). Валидируем формат
            # (Google Sheets ID — [A-Za-z0-9_-]); пустой/кривой → фолбэк на env.
            spreadsheet_id = qs.get("spreadsheet_id", [""])[0]
            if spreadsheet_id and not re.fullmatch(r"[A-Za-z0-9_-]{20,60}", spreadsheet_id):
                self._send_json(400, {"error": "bad spreadsheet_id"})
                return

            if cmd == "STOP":
                with _lock:
                    was_running = _is_running()
                    _state["gen"] += 1
                    _stop_current()
                    _state["proc"] = None
                _write_status("ОСТАНОВЛЕН", command="—", progress="")
                msg = "Сбор остановлен" if was_running else "Ничего не было запущено"
                self._send_json(200, {"ok": True, "message": msg, "was_running": was_running})
                print(f"[{datetime.now():%H:%M:%S}] Команда: STOP (был_запущен={was_running})")
                return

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
                t = threading.Thread(target=_run_parser, args=(cmd, gen, project or None, limit, spreadsheet_id or None), daemon=True)
                t.start()

            msg = f"Запущен: {cmd}" + (f" [{project}]" if project else "") + (f" лимит={limit}" if limit else "") + (" (предыдущий остановлен)" if was_running else "")
            self._send_json(200, {"ok": True, "message": msg})
            print(f"[{datetime.now():%H:%M:%S}] Команда: {cmd}{' ['+project+']' if project else ''}{' limit='+str(limit) if limit else ''} (gen={gen}, был_запущен={was_running})")

        else:
            self._send_json(404, {"error": "not found"})


def main():
    # стартовая подчистка осиротевших процессов
    _kill_strays()
    _write_status("IDLE", command="—")
    # Слушаем только localhost — снаружи доступ только через nginx (TLS).
    server = HTTPServer(("127.0.0.1", PORT), Handler)
    print(f"[{datetime.now():%H:%M:%S}] Сервер запущен на порту {PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
