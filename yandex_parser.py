"""
Парсер страниц ЖК на Яндекс Недвижимости.
Работает с innerText (отрендеренным текстом) — страница SPA, данные грузятся через JS.
Использует fetch_innertext_sync из browser.py.
"""

import re


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_metro(text: str) -> str:
    """
    Формат в тексте:
      Петровско-Разумовская\n \n17 мин.\nВладыкино\n \n17 мин.
    Берём первую станцию с временем.
    """
    # Паттерн: название станции, потом N мин.
    # Имя станции — в пределах ОДНОЙ строки ([ \w\-] без \n),
    # иначе склеивались две соседние станции («Ботаническая\nВладыкино»).
    m = re.search(
        r"([\w\-][ \w\-]{2,34}?)[ \t]*\n\s*\n?\s*(\d+)\s*мин",
        text, re.IGNORECASE
    )
    if m:
        station = _clean(m.group(1))
        mins = m.group(2)
        # Проверяем что следующий контекст про пешком/транспорт
        ctx = text[m.end():m.end() + 40].lower()
        if "пеш" in ctx:
            return f"{station}, {mins} мин. пешком"
        return f"{station}, {mins} мин."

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


def _extract_developer(text: str) -> str:
    """Формат: "Застройщик ГК «Основа»"."""
    m = re.search(r"застройщик\s+([^\n]{3,60}?)(?:\n|$)", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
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
    """Ставка ипотеки."""
    m = re.search(r"(?:ипотека|ставка)\s+(?:от\s+)?([\d,\.]+)\s*%", text, re.IGNORECASE)
    if m:
        return f"от {m.group(1)}%"
    if re.search(r"ипотек", text, re.IGNORECASE):
        return "Да"
    return ""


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
        "акции":          _extract_discount(text),
        "отделка":        _extract_finishing(text),
    }
