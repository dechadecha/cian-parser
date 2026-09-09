"""
Парсер сайтов застройщиков.
Извлекает данные через regex из текста страницы.
Сайты у всех разные — ориентируемся на типовые паттерны.
"""

import re
from bs4 import BeautifulSoup


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _get_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    # Убираем скрипты/стили
    for tag in soup(["script", "style", "noscript", "head"]):
        tag.decompose()
    return _clean(soup.get_text(" "))


# Известные станции московского метро + МЦД + МЦК + ближнее МО
_METRO_STATIONS = {
    # Метро Москвы
    "авиамоторная", "автозаводская", "академическая", "александровский сад",
    "алексеевская", "алма-атинская", "алтуфьево", "аннино", "арбатская",
    "аэропорт", "бабушкинская", "багратионовская", "балтийская", "баррикадная",
    "бауманская", "беговая", "белорусская", "беляево", "бибирево", "библиотека",
    "бирюлёво", "бит цевский", "боровицкая", "ботанический сад", "братиславская",
    "бульвар адмирала ушакова", "бульвар дмитрия донского", "бульвар рокоссовского",
    "бунинская аллея", "варшавская", "вднх", "владыкино", "водный стадион",
    "войковская", "волжская", "волоколамская", "воробьёвы горы", "выхино",
    "деловой центр", "дмитровская", "добрынинская", "домодедовская", "достоевская",
    "дубровка", "жулебино", "зябликово", "измайловская", "калужская",
    "кантемировская", "каховская", "каширская", "кировская", "китай-город",
    "кожуховская", "коломенская", "комсомольская", "коньково", "коптево",
    "котельники", "красногвардейская", "красносельская", "красные ворота",
    "краснопресненская", "крестьянская застава", "крылатское", "крымская",
    "кузнецкий мост", "кузьминки", "кунцевская", "курская", "кутузовская",
    "ленинский проспект", "лесопарковая", "лихоборы", "ломоносовский проспект",
    "лубянка", "люблино", "марксистская", "марьина роща", "марьино", "маяковская",
    "медведково", "международная", "менделеевская", "митино", "молодёжная",
    "мякинино", "нагатинская", "нагорная", "нахимовский проспект", "новогиреево",
    "новокосино", "новокузнецкая", "новослободская", "новые черёмушки",
    "новоясеневская", "октябрьская", "октябрьское поле", "орехово", "отрадное",
    "охотный ряд", "павелецкая", "парк культуры", "парк победы", "партизанская",
    "первомайская", "перово", "петровский парк", "петровско-разумовская",
    "пионерская", "планерная", "площадь ильича", "площадь революции", "полежаевская",
    "полянка", "пражская", "преображенская площадь", "пролетарская", "проспект вернадского",
    "проспект мира", "профсоюзная", "пушкинская", "пятницкое шоссе",
    "рассказовка", "речной вокзал", "рижская", "римская", "ростокино",
    "румянцево", "рязанский проспект", "савёловская", "саларьево", "свиблово",
    "севастопольская", "семёновская", "серпуховская", "смоленская", "сокол",
    "сокольники", "спартак", "спортивная", "сретенский бульвар", "строгино",
    "студенческая", "сухаревская", "сходненская", "таганская", "тверская",
    "театральная", "текстильщики", "тёплый стан", "технопарк", "тимирязевская",
    "третьяковская", "трубная", "тульская", "тургеневская", "тушинская",
    "угрешская", "улица 1905 года", "улица академика янгеля", "улица горчакова",
    "улица скобелевская", "улица старокачаловская", "университет", "филатов луг",
    "филёвский парк", "фили", "фонвизинская", "фрунзенская", "царицыно",
    "цветной бульвар", "черкизовская", "чертановская", "чеховская", "чистые пруды",
    "чкаловская", "шаболовская", "шипиловская", "шоссе энтузиастов", "щёлковская",
    "щукинская", "электрозаводская", "юго-западная", "южная", "ясенево",
    "хорошёвская", "хорошово", "ховрино", "хамовники", "шереметьевская",
    "стахановская", "нижегородская", "некрасовка", "лефортово",
    "косино", "юго-восточная", "окружная", "верхние лихоборы",
    "беломорская", "физтех", "лианозово", "яхромская", "челобитьево",
    # МЦК
    "площадь гагарина", "лужники", "кутузово", "деловой центр", "шелепиха",
    "хорошёво", "зорге", "панфиловская", "стрешнево", "балтийская", "коптево",
    "нижняя масловка", "рижская", "ростокино", "белокаменная", "бульвар рокоссовского",
    "андроновка", "площадь ильича", "дубровка", "автозаводская", "верхние котлы",
    "крымская", "лужники", "воробьёвы горы",
    # МЦД-1 (Одинцово — Лобня)
    "одинцово", "баковка", "сетунь", "рабочий посёлок", "тестовская", "белорусская",
    "савёловская", "марьина роща", "рижская", "окружная", "дегунино", "лианозово",
    "бескудниково", "долгопрудная", "новодачная", "шереметьевская", "лобня",
    # МЦД-2 (Нахабино — Подольск)
    "нахабино", "павшино", "красногорская", "опалиха", "аникеевка", "дедовск",
    "истра", "тушино", "подольск", "кутузовская", "фили",
    # МЦД-3 (Зеленоград — Раменское)
    "зеленоград-крюково", "крюково", "химки", "левобережная", "ховрино",
    "петровско-разумовская", "раменское",
    # МЦД-4 (Апрелевка — Железнодорожная)
    "апрелевка", "кокошкино", "победа", "аэропорт внуково", "солнечная",
    "мичуринец", "переделкино", "очаково", "матвеевская", "можайская",
    "железнодорожная", "реутов",
    # Популярные ближайшие города МО
    "балашиха", "красногорск", "люберцы", "мытищи", "королёв", "щёлково",
    "долгопрудный", "химки", "видное", "домодедово", "жуковский",
}


_METRO_PREFIX = r"(?:метро|мцд|мцк|м\.|ст\.?\s*метро|станци[яи])"


def _extract_metro(text: str) -> str:
    """Метро/МЦД/МЦК + время из текста сайта. Пример: 'м. Владыкино, 15 мин пешком'."""
    patterns = [
        # "метро/МЦД Название 15 минут пешком"
        _METRO_PREFIX + r"\s+([\w\s\-]{3,35}?),?\s*(\d+)\s*мин",
        # "до метро/МЦД Название 17 мин пешком"
        r"до\s+" + _METRO_PREFIX + r"\s+([\w\s\-]{3,35}?)\s+(\d+)\s*мин",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            station = _clean(m.group(1)).rstrip(",—–-").strip()
            if station.lower() not in _METRO_STATIONS:
                continue
            mins = m.group(2)
            ctx = text[m.start():m.end() + 30].lower()
            if "пеш" in ctx:
                return f"{station}, {mins} мин. пешком"
            elif "транспорт" in ctx or "авт" in ctx:
                return f"{station}, {mins} мин. транспортом"
            else:
                return f"{station}, {mins} мин."

    # fallback: просто название станции без времени
    for m in re.finditer(_METRO_PREFIX + r"\s+([\w\s\-]{3,35}?)(?:[,.\s]|$)", text, re.IGNORECASE):
        station = _clean(m.group(1)).rstrip(",—–-. ").strip()
        if station.lower() in _METRO_STATIONS:
            return station
    return ""


def _extract_deadline(text: str) -> str:
    """Срок сдачи: 'сдача в 4 кв. 2027' или '2027 год'."""
    patterns = [
        r"(?:сдач[аи]|ввод[аи]?\s+в\s+эксплуатаци[юи])\s+(?:в\s+)?(\d[^.]{0,30}(?:кв|квартал)[^.]{0,20}\d{4})",
        r"(\d{1,2}\s*(?:кв(?:артал)?\.?)\s*\d{4})\s*(?:года?)?",
        r"сдач[аи]\s+(?:дома|корпус[аов]*)?\s*(?:в\s+)?(\d{4})",
        r"сдаётся\s+в\s+(\d{4})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean(m.group(1))
    return ""


def _extract_prices(text: str) -> str:
    """Цены: 'от 15 млн ₽' или диапазон."""
    patterns = [
        r"(?:цен[аы]|стоимость)\s+(?:от|начинается? с|начиная с)\s+([\d\s,]+(?:млн|тыс)[^.]{0,20})",
        r"(?:квартир|студи[яи])\s+от\s+([\d\s,\.]+\s*(?:млн|тыс)\s*₽)",
        r"от\s+([\d\s,\.]+\s*(?:млн|тыс)\.?\s*₽)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean(m.group(1))
    return ""


def _extract_deadline_v2(text: str) -> str:
    """Расширенный поиск срока сдачи."""
    result = _extract_deadline(text)
    if result:
        return result
    # Ищем просто год рядом со словом "сдача"
    m = re.search(r"(?:срок сдач[аи]|планируем[ао]я сдача)[^\d]*(\d{4})", text, re.IGNORECASE)
    if m:
        return m.group(1)
    return ""


def _extract_mortgage(text: str) -> str:
    """Ипотека с сайта."""
    m = re.search(r"(?:ипотек[аи]|ставк[аи])\s+(?:от\s+)?([\d,\.]+)\s*%", text, re.IGNORECASE)
    if m:
        return f"от {m.group(1)}%"
    if re.search(r"ипотек", text, re.IGNORECASE):
        return "Да"
    return ""


# Мусор после сути рассрочки — формы заявки, кнопки. Обрезаем по ним, иначе
# жадный хвост засасывает «Имя Введите имя Телефон … Оставить заявку».
_INSTALL_STOP = re.compile(
    r"\s*(?:Имя\b|Фамили|Телефон|Введите|Оставит|Оставьте|Заявк|Я\s+соглас|"
    r"E-?mail|Почт|Номер\b|Позвонит|Перезвон|Показать|Отправ|Согласи|"
    r"Нажима|Политик|обработк)",
    re.IGNORECASE,
)


def _extract_installment(text: str) -> str:
    """Рассрочка с сайта."""
    patterns = [
        r"рассрочк[аи]\s+(?:без\s+процентов|0%|беспроцентн\w+)[^.]{0,80}",
        r"рассрочк[аи]\s+(?:с\s+)?(?:ПВ|первоначальным взносом)[^.]{0,80}",
        r"рассрочк[аи]\s+на\s+\d+[^.]{0,60}",
        r"(?:возможна|действует|предоставляем)\s+рассрочк[аи][^.]{0,80}",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = m.group(0)
            cut = _INSTALL_STOP.search(val)
            if cut:
                val = val[:cut.start()]
            return _clean(val).rstrip(" ,;–—-")[:150]
    return ""


def _extract_description(soup: BeautifulSoup) -> str:
    """
    Краткое описание проекта — для УТП.
    Ищем meta description, og:description, или первый крупный абзац.
    """
    # meta description
    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        return _clean(meta["content"])[:300]

    # og:description
    og = soup.find("meta", attrs={"property": "og:description"})
    if og and og.get("content"):
        return _clean(og["content"])[:300]

    # Первый абзац длиннее 80 символов в body
    for p in soup.find_all(["p", "div"], limit=50):
        t = _clean(p.get_text(" "))
        if 80 < len(t) < 400 and not re.search(r"cookie|javascript|©", t, re.I):
            return t

    return ""


def _extract_infrastructure(text: str) -> str:
    """Инфраструктура: паркинг, двор, детский сад и т.п."""
    keywords = [
        "подземный паркинг", "парковка", "детский сад", "школа", "фитнес",
        "бассейн", "закрытый двор", "консьерж", "лобби", "коворкинг",
        "спортивный зал", "ресторан", "кладовые",
    ]
    found = []
    for kw in keywords:
        if kw.lower() in text.lower():
            found.append(kw.capitalize())
    return "; ".join(found[:8])


def parse_site_page(html: str) -> dict:
    """
    Парсит страницу сайта застройщика.
    Возвращает dict с теми же ключами что и cian_parser, но только заполненные.
    """
    soup = BeautifulSoup(html, "html.parser")
    text = _clean(soup.get_text(" "))

    return {
        "метро":         _extract_metro(text),
        "срок_сдачи":    _extract_deadline_v2(text),
        "цены":          _extract_prices(text),
        "ипотека":       _extract_mortgage(text),
        "рассрочка":     _extract_installment(text),
        "инфраструктура": _extract_infrastructure(text),
        "утп":           _extract_description(soup),
    }


def merge_infra(*values: str) -> str:
    """
    Мерж списков инфраструктуры (через '; ' или '|') с дедупликацией
    отдельных пунктов (а не целых строк, как в merge()).
    """
    seen = []
    seen_lower = set()
    for v in values:
        for item in re.split(r"[;|]", v or ""):
            item = item.strip()
            if item and item.lower() not in seen_lower:
                seen.append(item)
                seen_lower.add(item.lower())
    return "; ".join(seen)


def format_parking(raw: str) -> str:
    """Приводит сырой текст паркинга к виду 'Парковка: подземная, гостевая'."""
    raw = _clean(raw)
    raw = re.sub(r"^Парковка\s*:?\s*", "", raw, flags=re.IGNORECASE).strip()
    if not raw:
        return ""
    if "," in raw:
        parts = [p.strip() for p in raw.split(",")]
    else:
        parts = re.split(r"\s+(?=[А-ЯA-Z])", raw)
    parts = [p.strip().rstrip(".").lower() for p in parts if p.strip()]
    seen = []
    for p in parts:
        if p and p not in seen:
            seen.append(p)
    if not seen:
        return ""
    return "Парковка: " + ", ".join(seen)


def merge(*values: str) -> str:
    """
    Мерж значений из нескольких источников (ЦИАН, сайт, Яндекс и т.д.).
    - Одинаковые → берём первое найденное
    - Разные → объединяем через ' | '
    - Пустые пропускаем
    """
    seen = []
    for v in values:
        v = (v or "").strip()
        if v and v not in seen:
            seen.append(v)
    return " | ".join(seen)


_RAW_NOISE = [
    r"\+7\s*[\(\d][\d\s\(\)\-]{8,}",                       # телефоны
    r"Написать в (?:чат|WhatsApp|Telegram|Max|Viber)",
    r"Заказать звонок|Перезвоните? мне|Показать телефоны?|Позвонить",
    r"Мы используем\s+куки[^.]{0,100}\.?",
    r"Соглашение об использовании",
    r"Ознакомлен\(а\)[^.]{0,150}\.",
    r"[Пп]олитик(?:а|ой|у|и) (?:обработки персональных данных|конфиденциальности|использования cookie)[^.]{0,60}",
    r"даю\s+согласие\s+на (?:их обработку|получение\s+рекламных рассылок)\.?",
    r"Чтобы изменить масштаб[^.]{0,120}\.?|Чтобы активировать карту[^⬇]{0,80}⬇️?|Активировать карту",
    r"Email\s+Имя\s+Номер телефона|Получить консультацию|Оставьте свой номер[^.]{0,80}",
    r"Записаться на экскурсию|Запросить лучшие предложения",
]
_RAW_NOISE_RE = re.compile("|".join(_RAW_NOISE), re.IGNORECASE)


def clean_raw_text(text: str) -> str:
    """
    Чистка сырого текста сайта перед записью в Сырые_данные (уходит в Gemini):
    телефоны, кнопки мессенджеров, куки/согласия, подряд идущие повторы блоков.
    Цель — впихнуть больше полезного контента в лимит 8000 символов.
    """
    text = _RAW_NOISE_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Схлопываем подряд идущие дубли крупных фрагментов (карусели повторяют блоки)
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"(.{60,600}?)\s+\1", r"\1", text)
    return text


# Пометка для поля, которого нет НИ в одном источнике (ЦИАН/сайт/Яндекс).
# Чтобы человек видел: это не «не обработано», а «искали — не нашли».
NOT_FOUND = "данные не найдены (ЦИАН/сайт/Яндекс)"


def _is_blank(v: str) -> bool:
    return (not v) or (not v.strip()) or (v.strip() == NOT_FOUND)


def strip_placeholder(v: str) -> str:
    """NOT_FOUND → '' — чтобы при перечтении ячейки/мерже он считался пустым."""
    return "" if _is_blank(v) else v


def richest_first(*values: str) -> list:
    """Непустые значения (без плейсхолдера), богатейшее (длиннее) — первым.
    Списочные merge_* берут первое как базу → так база самая полная, а дедуп
    срезает почти-повторы из более бедных источников."""
    vals = [v.strip() for v in values if not _is_blank(v)]
    return sorted(vals, key=len, reverse=True)


def mark_if_empty(v: str) -> str:
    """Пусто/плейсхолдер → NOT_FOUND; иначе значение как есть."""
    return v if not _is_blank(v) else NOT_FOUND


def merge_floors(*values: str) -> str:
    """
    Мерж этажности: «Этажность 5–31, 5 корпусов» и «Этажность от 5 до 31» —
    одно и то же. Если числа нового значения уже покрыты ранее взятым —
    пропускаем (оставляя самый информативный первый вариант).
    """
    kept, kept_digits = [], []
    for v in values:
        v = (v or "").strip()
        if not v:
            continue
        digits = set(re.findall(r"\d+", v))
        # уже покрыто более информативным (или равным, но не короче) значением
        if any(digits < d or (digits == d and len(v) <= len(k))
               for k, d in zip(kept, kept_digits)):
            continue
        # новое значение шире/информативнее — выкидываем покрытые им старые
        pairs = [(k, d) for k, d in zip(kept, kept_digits)
                 if not (d < digits or (d == digits and len(k) < len(v)))]
        kept = [k for k, _ in pairs]
        kept_digits = [d for _, d in pairs]
        kept.append(v)
        kept_digits.append(digits)
    return " | ".join(kept)


_STOP_WORDS = {"с", "и", "в", "на", "от", "до", "по", "для", "к", "у", "о"}


def _norm_for_contains(s: str) -> str:
    s = re.sub(r"[–—−]", "-", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def merge_contains(*values: str) -> str:
    """
    Мерж с дедупликацией по вхождению: если новое значение целиком содержится
    в уже взятом (после нормализации) — пропускаем; если наоборот шире — заменяем.
    Для срока сдачи и лотов: «4 кв. 2027» ⊂ «Сдача в 4 кв. 2027, есть сданные».
    """
    kept = []
    for v in values:
        v = (v or "").strip()
        if not v:
            continue
        nv = _norm_for_contains(v)
        skip = False
        for i, k in enumerate(kept):
            nk = _norm_for_contains(k)
            if nv in nk:
                skip = True
                break
            if nk in nv:
                kept[i] = v
                skip = True
                break
        if not skip:
            kept.append(v)
    return " | ".join(kept)


def merge_prices(*values: str) -> str:
    """
    Мерж цен: первый непустой источник (ЦИАН) — база. Остальные добавляем,
    только если их числа существенно новые: «16,34 — 74,26 млн» после
    «16,34–74,25 млн» — дубль с округлением, пропускаем (совпадение чисел ≥60%).
    """
    kept, base_nums = [], set()
    for v in values:
        v = (v or "").strip()
        if not v:
            continue
        nums = set(re.findall(r"\d+", v))
        if kept and nums:
            overlap = len(nums & base_nums) / len(nums)
            if overlap >= 0.6:
                continue
        kept.append(v)
        base_nums |= nums
    return " | ".join(kept)


def merge_features(*values: str) -> str:
    """
    Мерж списков характеристик (видовые/акции/инфраструктура) по отдельным
    пунктам с нечёткой дедупликацией: пункты, совпадающие по ≥70% значимых
    слов (по основам — «Скидка»/«Скидки», «подземный»/«подземная» = одно
    слово), считаются дублями — остаётся самый подробный (длинный) вариант.
    """
    def _stems(text: str) -> set:
        words = re.findall(r"[а-яёa-z0-9]+", text.lower())
        return {w[:5] for w in words if w not in _STOP_WORDS}

    kept = []  # (stems, text)
    for v in values:
        for part in re.split(r"[|;]", v or ""):
            part = _clean(part)
            if not part:
                continue
            stems = _stems(part)
            if not stems:
                continue
            dup_i = None
            for i, (ks, _) in enumerate(kept):
                inter = len(stems & ks)
                smaller = min(len(stems), len(ks)) or 1
                if inter / smaller >= 0.7:
                    dup_i = i
                    break
            if dup_i is None:
                kept.append((stems, part))
            elif len(part) > len(kept[dup_i][1]):
                kept[dup_i] = (stems, part)
    return "; ".join(t for _, t in kept)


def merge_metro(*values: str) -> str:
    """
    Мерж метро из разных источников с дедупликацией по станции:
    «Владыкино, 17 мин.» и «м. Владыкино 4 мин пешком...» — одна станция,
    оставляем самый подробный (длинный) вариант. Прочее (ТТК/МКАД) сохраняем.
    """
    kept, order = {}, []
    # Разделители: | и ; всегда, запятая — только перед новой станцией/ТТК
    # («…4 мин пешком, 15 мин на транспорте» через запятую резать нельзя)
    _split_re = r"[|;]|,(?=\s*(?:м\.|МЦК|МЦД|\d+\s*минут?\s+до))"
    for v in values:
        for part in re.split(_split_re, v or ""):
            part = _clean(part)
            if not part:
                continue
            m = re.match(r"(?:м\.\s*|МЦК\s*|МЦД\s*)?([А-ЯЁа-яё][А-ЯЁа-яё\- ]{2,30}?)\s*,?\s*\d", part)
            key = m.group(1).strip().lower() if m else part.lower()
            # Дубли и по пересечению слов: «ботаническая владыкино» = «владыкино»
            # (артефакт склейки двух станций старым Яндекс-регэкспом)
            words = set(key.split())
            match_key = key if key in kept else next(
                (k for k in order if words & set(k.split())), None)
            if match_key is not None:
                if len(part) > len(kept[match_key]):
                    kept[match_key] = part
            else:
                kept[key] = part
                order.append(key)
    return "; ".join(kept[k] for k in order)


def merge_mortgage(*values: str) -> str:
    """
    Мерж ипотеки: если хоть в одном источнике есть ставка (цифры) —
    голые «Да» выкидываем. Каждый вариант со ставкой пишем с префиксом
    «Ипотека», без дублей слова: «Да | от 3,9%» → «Ипотека от 3,9%».
    """
    with_rate, plain = [], []
    for v in values:
        v = (v or "").strip()
        if not v:
            continue
        if re.search(r"\d", v):
            # убираем уже имеющийся префикс, чтобы не было «Ипотека Ипотека от 3,9%»
            v = re.sub(r"^ипотека[:\s]*", "", v, flags=re.IGNORECASE).strip()
            v = f"Ипотека {v}"
            if v not in with_rate:
                with_rate.append(v)
        elif v not in plain:
            plain.append(v)
    return " | ".join(with_rate if with_rate else plain)
