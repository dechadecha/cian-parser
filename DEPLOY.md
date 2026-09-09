# Развёртывание на новом хосте

Пошаговая инструкция: поднять парсер с нуля на своём сервере и своей Google-таблице. Разделено на две части — **Google** (таблица, сервис-аккаунт, Apps Script) и **сервер** (ВПС с Python).

Порядок роли не играет, но удобнее начать с Google — оттуда возьмёшь значения для `.env`.

---

## Что понадобится заранее

- VPS на Ubuntu/Debian, **с российским или иным IP, откуда открывается ЦИАН** (не обязателен — работаем через прокси, но домашний/облачный IP без прокси ЦИАН отдаёт 403)
- Домен (или поддомен), который можно направить на VPS — для HTTPS
- Аккаунт Google + доступ в [Google Cloud Console](https://console.cloud.google.com)
- Ключ Gemini API из Google AI Studio — для разбора текстов через ИИ
- Резидентные прокси (напр. proxys.io) — список `host:port:логин:пароль`

---

## Часть 1. Google

### 1.1. Таблица

Скопируй рабочую таблицу-шаблон (или создай вкладки вручную). Обязательные листы и **заголовки первой строки**:

**`Справочник_проектов`** — что парсить (по строке на проект):
```
Проект | ЦИАН URL | Сайт URL | Гео | Примечание | domains_extra | campaign_markers | Яндекс URL
```

**`Библиотека_данных`** — куда пишутся результаты (20 колонок A–T, порядок важен — по нему тянут VLOOKUP):
```
Проект | ЦИАН URL | Сайт URL | Застройщик | Рассрочка | Ипотека |
Наличие лотов в продаже | Этажность, корпуса, очередь | Цены, за лот, за кв. метр |
Срок сдачи | Инфраструктура, закрытая территория | Видовые характеристики, паркинг и т.п. |
Метро, удалённость | Статус дома — клубный, закрытая территория | Текущие скидки/акции |
УТП в объявлениях | Комментарии | Источник ЦИАН | Источник сайт | Дата обновления
```

**`Сырые_данные`** — сырые тексты (вход для Gemini):
```
Проект | ЦИАН URL | Сырой текст ЦИАН | Сырой текст сайта | Дата парсинга | Статус
```

**`Списки_конкурентов`** *(опционально, для матриц)* — по столбцу на «наш» проект: строка 1 = бренд владельца столбца, ниже — имена конкурентов.

Скопируй **ID таблицы** из URL: `docs.google.com/spreadsheets/d/`**`ЭТОТ_КУСОК`**`/edit`.

### 1.2. Сервис-аккаунт

1. [Google Cloud Console](https://console.cloud.google.com) → создать проект (или взять свой).
2. **APIs & Services → Library** → включить **Google Sheets API**.
3. **APIs & Services → Credentials → Create Credentials → Service Account** → создать.
4. У созданного аккаунта: **Keys → Add Key → JSON** → скачается файл. Переименуй в `service_account.json`.
5. Открой файл, скопируй поле `client_email` (вида `...@....iam.gserviceaccount.com`).
6. **Расшарь таблицу** на этот email (кнопка «Настройки доступа» в таблице, права «Редактор»). **Без этого будет 403** — сервис-аккаунт не увидит таблицу.

### 1.3. Apps Script

1. В таблице: **Расширения → Apps Script**.
2. Создай три файла кода и вставь содержимое из папки `appscript/` репозитория:
   - `parser_control.gs` — меню и статус-диалог
   - `haiku_extract.gs` — Web App для разбора через Gemini
   - `сырые_данные.gs` — вспомогательные функции листов
3. **⚙ Настройки проекта → Свойства скрипта** → добавь:

   | Ключ | Значение |
   |------|----------|
   | `GEMINI_API_KEY` | ключ из Google AI Studio |
   | `GEMINI_MODEL` | `gemini-3.6-flash` |
   | `SERVER_SECRET` | **длинный случайный** секрет (сгенерируй, см. ниже) — им же настроишь `.env` на сервере |
   | `SERVER_BASE_URL` | `https://твой-домен` (адрес сервера, без слэша в конце) |
   | `LLM_DAILY_MAX` | `600` (потолок проектов/день, опционально) |
   | `LLM_BATCH` | `20` (сколько проектов обрабатывает один вызов Web App) |

   Секрет удобно сгенерить: `python3 -c "import secrets,string; print(''.join(secrets.choice(string.ascii_letters+string.digits) for _ in range(40)))"`

4. Запусти из редактора `testGemini`. Если модель недоступна ключу, запусти `testGeminiModels` и выбери доступную `generateContent`-модель в `GEMINI_MODEL`.
5. **Разверни Gemini Web App**: *Развернуть → Новое развёртывание → тип «Веб-приложение»*, «Выполнять как: Я», «Доступ: Все» → **Развернуть**. Скопируй выданный **URL** (`.../exec`) — он пойдёт в `.env` как `LLM_WEBAPP_URL`.
6. Обнови страницу таблицы — появится меню **«🤖 ЦИАН Парсер»**.

---

## Часть 2. Сервер (VPS)

### 2.1. Код и зависимости

```bash
git clone <repo-url> cian_parser
cd cian_parser
cp .env.example .env
```

Положи рядом два файла:
- `service_account.json` — из шага 1.2
- `proxies.txt` — прокси построчно, формат `host:port:логин:пароль`

Заполни `.env`:
```bash
SERVER_SECRET=<тот же секрет, что в Script Properties>
LLM_WEBAPP_URL=<URL из шага 1.5>
LLM_BATCH_SIZE=20
# SPREADSHEET_ID не нужен — приходит от Apps Script
```

Закрой доступ к локальным секретам другим пользователям сервера:

```bash
chmod 600 .env service_account.json proxies.txt
```

Запусти установку:
```bash
./setup.sh
```
Он создаст `venv`, поставит зависимости и Chromium для Playwright, сгенерирует systemd-юнит. Если Chromium не запустится — доставь системные библиотеки:
```bash
sudo ./venv/bin/playwright install-deps chromium
```

### 2.2. Автозапуск (systemd)

```bash
sudo cp deploy/cian-parser.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cian-parser
systemctl status cian-parser        # должно быть active (running)
```
Сервер слушает `127.0.0.1:3010` — снаружи напрямую недоступен (это правильно).

### 2.3. nginx + HTTPS

Направь DNS свой домен → IP сервера (A-запись). Затем:

```bash
sudo apt install nginx certbot python3-certbot-nginx
```

Создай `/etc/nginx/sites-available/cian` (замени домен):
```nginx
server {
    listen 80;
    listen [::]:80;
    server_name твой-домен;

    location / {
        proxy_pass http://127.0.0.1:3010;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_cache off;
    }
}
```
```bash
sudo ln -s /etc/nginx/sites-available/cian /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d твой-домен      # выпустит TLS и настроит redirect на HTTPS
sudo systemctl reload nginx
```

`X-Real-IP` обязателен — по нему сервер считает rate-limit.

---

## Часть 3. Проверка

```bash
# на сервере — сервер отвечает и секрет совпадает:
curl -s -H "X-Auth-Secret: <твой секрет>" https://твой-домен/status
# → {"status": "IDLE", ...}

# публичный безопасный health-check, без секрета:
curl -s https://твой-домен/public-status
# → {"service":"online","parser":"idle",...}
```

Корень `https://твой-домен/` показывает тот же безопасный статус простым текстом и обновляется раз в 2 секунды. Полный лог, названия проектов и управление доступны только через защищённые эндпоинты.

В таблице: **🤖 ЦИАН Парсер → 🎯 Один проект** → введи название проекта из `Справочник_проектов`. Открой **📊 Статус** — должен пойти прогресс, а строка проекта заполниться в `Библиотека_данных`.

Если ИИ-шаг молчит — проверь, что `LLM_WEBAPP_URL` в `.env` верный и `SERVER_SECRET` совпадает со Script Properties.

---

## Шпаргалка соответствия секретов

Один секрет `SERVER_SECRET` хранится в двух местах и **должен совпадать**:

| Где | Что |
|-----|-----|
| `.env` на сервере | `SERVER_SECRET=...` — сервер принимает `/run` и `/status`; им же ходит в Gemini Web App |
| Script Properties (Apps Script) | `SERVER_SECRET` — `parser_control.gs` шлёт его серверу, `haiku_extract.gs` им проверяет входящие |

`GEMINI_API_KEY` хранится **только** в Script Properties. В `.env`, Python-код и Git его не копировать. `LLM_WEBAPP_URL` хранится в `.env`: это не API-ключ, но его также не нужно хардкодить в `server.py`.

ID таблицы нигде не прописан — Apps Script передаёт `ss.getId()` в каждом запросе, парсер пишет в вызвавшую его таблицу. Один сервер обслуживает сколько угодно таблиц (лишь бы каждая была расшарена на сервис-аккаунт).

---

## Типовые ошибки

| Симптом | Причина |
|---------|---------|
| `403` при `open_by_key` | таблица не расшарена на `client_email` сервис-аккаунта |
| Все запросы `/run` → 403 | `SERVER_SECRET` в `.env` и Script Properties не совпадают (или пуст) |
| ЦИАН отдаёт короткую страницу/403 | кончился трафик прокси (HTTP 407) или прокси не заданы |
| Gemini ничего не пишет | неверный `LLM_WEBAPP_URL`, не задан `GEMINI_API_KEY`, модель недоступна ключу или выбран дневной лимит |
| Gemini API 404 по модели | модель закрыта для новых аккаунтов; запусти `testGeminiModels` и обнови `GEMINI_MODEL` |
| Домен открывается только по HTTP | DNS ещё не разошёлся или Certbot не запускался; проверь A-запись, затем `sudo certbot --nginx -d <домен>` |
| Сервер не встаёт после ребута | не установлен systemd-юнит (шаг 2.2) |
| Сайты застройщиков — пустышки/404 | не режь CSS в `browser.py` (SPA без стилей падают в 404-заглушку) |
