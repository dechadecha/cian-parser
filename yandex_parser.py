"""
Парсер страниц ЖК на Яндекс Недвижимости.
Возвращает тот же набор полей что cian_parser, но только заполненные.
Используется как третий источник после ЦИАН и сайта застройщика.
"""

import re
from bs4 import BeautifulSoup


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _get_text(soup) -> str:
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return _clean(soup.get_text(" "))


def _extract_metro(text: str) -> str:
    """Метро/МЦД из текста Яндекс Недвижимости."""
    # "м. Владыкино 17 мин. пешком" / "МЦД Одинцово 12 мин."
    m = re.search(
        r"(?:м\.|метро|мцд|мцк)\s+([\w\s\-]{3,35}?)\s+(\d+)\s*мин",
        text, re.IGNORECASE
    )
    if m:
        station = _clean(m.group(1)).rstrip(",—–-").strip()
        mins = m.group(2)
        ctx = text[m.start():m.end() + 30].lower()
        if "пеш" in ctx:
            return f"{station}, {mins} мин. пешком"
        return f"{station}, {mins} мин."

    # fallback — просто название рядом с "метро"
    m = re.search(r"(?:м\.|метро)\s+([\w\s\-]{3,35}?)(?:[,.\n]|$)", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1)).rstrip(",—–-. ").strip()
    return ""


def _extract_prices(text: str) -> str:
    """Цены: 'от X млн ₽' или диапазон."""
    # "от 15,5 млн ₽" / "15,5–74,3 млн ₽"
    m = re.search(r"([\d,\s]+(?:–|-)\s*[\d,\s]+млн\s*₽)", text)
    if m:
        return _clean(m.group(1))
    m = re.search(r"от\s+([\d,]+\s*млн\s*₽)", text, re.IGNORECASE)
    if m:
        return f"от {_clean(m.group(1))}"
    return ""


def _extract_deadline(text: str) -> str:
    """Срок сдачи."""
    patterns = [
        r"сдача\s+(?:в\s+)?(\d\s*(?:кв|квартал)[^.]{0,20}\d{4})",
        r"(\d{1,2}\s*(?:кв\.?|квартал)\s*\d{4})",
        r"сдача\s+в\s+(\d{4})",
        r"сдан\s+в\s+(\d{4})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return _clean(m.group(1))
    return ""


def _extract_developer(text: str) -> str:
    """Застройщик."""
    m = re.search(r"застройщик[:\s]+([^\n,]{3,60}?)(?:\n|,|$)", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    return ""


def _extract_mortgage(text: str) -> str:
    """Ипотека."""
    m = re.search(r"ипотек[аи]\s+(?:от\s+)?([\d,\.]+)\s*%", text, re.IGNORECASE)
    if m:
        return f"от {m.group(1)}%"
    if re.search(r"ипотек", text, re.IGNORECASE):
        return "Да"
    return ""


def _extract_floors(text: str) -> str:
    """Этажность."""
    m = re.search(r"(?:этажей|этажность)[:\s]+(\d+(?:\s*[-–]\s*\d+)?)", text, re.IGNORECASE)
    if m:
        return f"Этажность {_clean(m.group(1))}"
    m = re.search(r"(\d+)-этажн", text, re.IGNORECASE)
    if m:
        return f"Этажность {m.group(1)}"
    return ""


def _extract_class(text: str) -> str:
    """Класс жилья."""
    m = re.search(r"класс[:\s]+(бизнес|комфорт\+?|премиум|элит|стандарт|клубн)", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    # Иногда просто написано "Бизнес-класс"
    m = re.search(r"(бизнес|комфорт\+?|премиум|элит|клубн\w+)\s*[-–]?\s*класс", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    return ""


def _extract_lots(text: str) -> str:
    """Количество лотов."""
    m = re.search(r"(\d+)\s*(?:квартир|лот|объект)", text, re.IGNORECASE)
    if m:
        return f"{m.group(1)} квартир"
    return ""


def _extract_infrastructure(text: str) -> str:
    """Инфраструктура."""
    keywords = [
        "подземный паркинг", "парковка", "детский сад", "школа", "фитнес",
        "бассейн", "закрытый двор", "консьерж", "лобби", "коворкинг",
        "спортивный зал", "ресторан", "кладовые",
    ]
    found = [kw.capitalize() for kw in keywords if kw.lower() in text.lower()]
    return "; ".join(found[:8])


def parse_yandex_page(html: str) -> dict:
    """
    Парсит страницу ЖК на Яндекс Недвижимости.
    Возвращает dict с заполненными полями (пустые поля опускаются).
    """
    soup = BeautifulSoup(html, "html.parser")
    text = _get_text(soup)

    return {
        "метро":         _extract_metro(text),
        "цены":          _extract_prices(text),
        "срок_сдачи":    _extract_deadline(text),
        "застройщик":    _extract_developer(text),
        "ипотека":       _extract_mortgage(text),
        "этажность":     _extract_floors(text),
        "статус_дома":   _extract_class(text),
        "наличие_лотов": _extract_lots(text),
        "инфраструктура": _extract_infrastructure(text),
    }
