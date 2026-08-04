"""
Парсер страниц ЖК на Яндекс Недвижимости.
Работает с innerText (отрендеренным текстом) — страница SPA, данные грузятся через JS.
Использует fetch_innertext_sync из browser.py.
"""

import re


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_metro(text: str) -> str:
    r"""
    Формат в тексте (шапка страницы):
      Владыкино\n \n17 мин.\nФонвизинская\n \n19 мин.\nОстанкино\n \n12 мин.
    Берём ВСЕ станции из шапки (первые ~2500 символов, дальше — мусор).
    Имя станции — в пределах одной строки ([ \w\-] без \n), иначе
    склеивались две соседние станции («Ботаническая\nВладыкино»).
    """
    head = text[:2500]
    stations, seen = [], set()
    for m in re.finditer(r"([\w\-][ \w\-]{2,34}?)[ \t]*\n\s*\n?\s*(\d+)\s*мин", head, re.IGNORECASE):
        station = _clean(m.group(1))
        if station.lower() in seen or len(station) < 3:
            continue
        seen.add(station.lower())
        mins = m.group(2)
        ctx = head[m.end():m.end() + 40].lower()
        suffix = " пешком" if "пеш" in ctx else ""
        stations.append(f"{station}, {mins} мин.{suffix}")
        if len(stations) >= 4:
            break
    if stations:
        return "; ".join(stations)

    # Fallback: "до метро X, Y мин"
    m = re.search(r"(?:метро|мцд|мцк)\s+([\w\s\-]{3,35}?),?\s*(\d+)\s*мин", text, re.IGNORECASE)
    if m:
        return f"{_clean(m.group(1))}, {m.group(2)} мин."
    return ""


def _extract_prices(text: str) -> str:
    """
    Формат: "16,34 — 74,26 млн ₽"
    """
    m = re.search(r"([\d,]+\s*[–—-]\s*[\d,]+\s*млн\s*₽)", text)
    if m:
        return _clean(m.group(1))
    m = re.search(r"от\s+([\d,]+\s*млн\s*₽)", text, re.IGNORECASE)
    if m:
        return f"от {_clean(m.group(1))}"
    return ""


def _extract_deadline(text: str) -> str:
    """Формат: "сдача 4 кв. 2027" или "Сдача 4 кв. 2027, есть сданные"."""
    m = re.search(r"сдача\s+(\d\s*кв\.?\s*\d{4})", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    m = re.search(r"(\d{1,2}\s*кв\.?\s*\d{4})", text)
    if m:
        return _clean(m.group(1))
    return ""


# Девел. метрики, идущие СРАЗУ после имени главного застройщика в блоке
# «Об объекте» (Топ-4 застройщиков / 191 дом в 35 ЖК / Сдано / Строятся).
# По ним отличаем главный блок от карусели «похожие ЖК» (там после имени
# идёт название ЖК + метро, метрик нет).
_DEV_STATS = re.compile(r"Топ-\d|в рейтинге|\d+\s*дом|сдано|строят", re.IGNORECASE)
# Имя-описание, а не название компании («Застройщик известен своим…»).
_DEV_JUNK = re.compile(
    r"^(известен|работает|возвод|специализ|основан|сохранил|решил|катего|это|—)",
    re.IGNORECASE,
)


def _clean_dev(name: str) -> str:
    name = re.sub(r"\s*\+\s*ещё\s*\d+.*$", "", name)          # хвост «+ ещё 1»
    name = name.replace("«", "").replace("»", "").replace('"', "").strip()
    return _clean(name)


def _extract_developer(text: str) -> str:
    """Имя главного застройщика из блока «Об объекте» на Яндексе.

    Формат в тексте: "Застройщик MR\\nТоп-4\\n…" или
    "Застройщик «СТРАНА Девелопмент» + ещё 1\\n10 сдано16 строят".
    """
    # 1) Имя, за которым идут девелоперские метрики → это главный блок,
    #    а не карусель «похожие» (её пропускаем).
    for m in re.finditer(r"[Зз]астройщик\s+([^\n]{2,60})", text):
        name = m.group(1).strip()
        if _DEV_JUNK.match(name):
            continue
        before = text[max(0, m.start() - 30):m.start()].lower()
        if "специализ" in before:   # НАО «СЗ …» — юрлицо-застройщик, не бренд
            continue
        if _DEV_STATS.search(text[m.end():m.end() + 80]):
            return _clean_dev(name)
    # 2) Запасной: первое вменяемое «Застройщик <Имя>» (не описание, не юрлицо).
    for m in re.finditer(r"[Зз]астройщик\s+([^\n]{2,60})", text):
        name = m.group(1).strip()
        before = text[max(0, m.start() - 30):m.start()].lower()
        if not _DEV_JUNK.match(name) and "специализ" not in before:
            return _clean_dev(name)
    return ""


def _extract_class(text: str) -> str:
    """Формат: "Класс жилья\nбизнес" или просто "бизнес" рядом с ценой."""
    m = re.search(r"класс жилья\s*\n?\s*([\w\-\+]+)", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    # Иногда просто "бизнес" / "премиум" / "комфорт" в карточке
    m = re.search(r"\n(бизнес|премиум|комфорт\+?|элит|клубн\w+)\n", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    return ""


def _extract_floors(text: str) -> str:
    """Формат: "Этажность\nот 5 до 31" или "от 5 до 31 этаж"."""
    m = re.search(r"этажность\s*\n?\s*(от\s+\d+\s+до\s+\d+|\d+(?:\s*[-–]\s*\d+)?)", text, re.IGNORECASE)
    if m:
        return f"Этажность {_clean(m.group(1))}"
    m = re.search(r"(\d+)-этажн", text, re.IGNORECASE)
    if m:
        return f"Этажность {m.group(1)}"
    return ""


def _extract_lots(text: str) -> str:
    """Количество квартир из заголовка."""
    m = re.search(r"(\d+)\s*(?:квартир|лот|объект)", text, re.IGNORECASE)
    if m:
        return f"{m.group(1)} квартир"
    return ""


def _extract_mortgage(text: str) -> str:
    """Ставка ипотеки. Приоритет — минимальная льготная из ипотечного блока."""
    # «27 ипотечных программ со ставкой от 3.5%»
    m = re.search(r"ипотечных программ со ставкой от\s*([\d,\.]+)\s*%", text, re.IGNORECASE)
    if m:
        return f"от {m.group(1)}% (льготная)"
    # «Льготная ипотека\nСемейная, военная\nот 3.5%»
    m = re.search(r"Льготная ипотека\s*\n[^\n]*\n\s*от\s*([\d,\.]+)\s*%", text, re.IGNORECASE)
    if m:
        return f"от {m.group(1)}% (льготная)"
    m = re.search(r"(?:ипотека|ставка)\s+(?:от\s+)?([\d,\.]+)\s*%", text, re.IGNORECASE)
    if m:
        return f"от {m.group(1)}%"
    if re.search(r"ипотек", text, re.IGNORECASE):
        return "Да"
    return ""


def _extract_promos(text: str) -> tuple:
    """
    Блок «Скидки и акции»: пары заголовок → полное описание (с датами и
    условиями). Рассрочка отделяется в своё поле.
      Скидка до 10%
      Скидка до 10% на ограниченное количество квартир ... до 31.07.2026 г.
      Подробнее
    """
    m = re.search(
        r"Скидки и акции\n(.*?)(?:Только для вас|Добавьте в избранное|Показать все акции|Квартиры от застройщика|$)",
        text, re.DOTALL
    )
    if not m:
        return "", ""
    lines = [l.strip() for l in m.group(1).splitlines()
             if l.strip() and l.strip() not in ("Подробнее", "Подписаться")]
    # Признак реальной акции — а не пункта навигации, случайно попавшего в блок
    _PROMO_RE = re.compile(r"скидк|рассрочк|ипотек|подар|выгод|трейд|кешбэк|%|₽", re.IGNORECASE)
    promos, рассрочка = [], []
    i = 0
    while i < len(lines):
        title = lines[i]
        desc = lines[i + 1] if i + 1 < len(lines) else ""
        if not _PROMO_RE.search(title + " " + desc):
            i += 1  # навигация/мусор — сдвигаемся на одну строку, не на пару
            continue
        entry = desc if desc and len(desc) > len(title) else title
        if "рассрочк" in (title + desc).lower():
            рассрочка.append(entry)
        else:
            promos.append(entry)
        i += 2
    return "; ".join(promos[:5]), "; ".join(рассрочка[:2])


def _extract_invest(text: str) -> str:
    """Оценки Яндекса: стоимость жилья, окупаемость (аренду не берём)."""
    parts = []
    for label in ("Стоимость жилья", "Окупаемость"):
        m = re.search(re.escape(label) + r"\s*\n+\s*([А-Яа-яё ]{3,25}?)\s*\n", text)
        if m:
            parts.append(f"{label.lower()}: {_clean(m.group(1)).lower()}")
    return ("Оценка Яндекса — " + "; ".join(parts)) if parts else ""


def _extract_finishing(text: str) -> str:
    """Отделка."""
    m = re.search(r"отделка\s*\n?\s*([\w\s]+?)(?:\n|$)", text, re.IGNORECASE)
    if m:
        val = _clean(m.group(1))
        if len(val) < 60:
            return val
    return ""


def _extract_infrastructure(text: str) -> str:
    """Инфраструктура из текста."""
    keywords = [
        "подземный паркинг", "парковка", "детский сад", "школа", "фитнес",
        "бассейн", "закрытый двор", "консьерж", "лобби", "коворкинг",
        "спортивный зал", "ресторан", "кладовые",
    ]
    found = [kw.capitalize() for kw in keywords if kw.lower() in text.lower()]
    return "; ".join(found[:8])


def _extract_discount(text: str) -> str:
    """Акции/скидки."""
    m = re.search(r"(скидк[аи]\s+(?:до\s+)?[\d]+\s*%[^.\n]{0,80})", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    m = re.search(r"(акци[яи][^.\n]{0,80})", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    return ""


def parse_yandex_page(text: str) -> dict:
    """
    Парсит innerText страницы ЖК на Яндекс Недвижимости.
    Принимает text (не HTML) — результат page.evaluate('document.body.innerText').
    """
    акции, рассрочка = _extract_promos(text)
    if not акции:
        акции = _extract_discount(text)
    return {
        "метро":          _extract_metro(text),
        "цены":           _extract_prices(text),
        "срок_сдачи":     _extract_deadline(text),
        "застройщик":     _extract_developer(text),
        "ипотека":        _extract_mortgage(text),
        "этажность":      _extract_floors(text),
        "статус_дома":    _extract_class(text),
        "наличие_лотов":  _extract_lots(text),
        "инфраструктура": _extract_infrastructure(text),
        "акции":          акции,
        "рассрочка":      рассрочка,
        "отделка":        _extract_finishing(text),
        "инвест":         _extract_invest(text),
    }
