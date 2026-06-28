"""
Парсер страниц коммерческой недвижимости на ЦИАН.
Страницы SPA — данные берём через innerText.
URL-паттерны:
  /biznes-centr-*/
  /torgovyy-centr-*/
  /skladskoy-kompleks-*/
  /ofisno-skladskoy-kompleks-*/
  /proizvodstvenno-skladskoy-kompleks-*/
"""

import re


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_class(text: str) -> str:
    """Класс здания (A/B/C) и масштаб (для ТЦ)."""
    parts = []
    m = re.search(r"\nКласс\n([A-CА-Яa-c\+]+)", text)
    if m:
        parts.append(f"Класс {_clean(m.group(1))}")
    m = re.search(r"\nМасштаб\n([\w]+)", text)
    if m:
        parts.append(_clean(m.group(1)))
    return "; ".join(parts)


def _extract_area(text: str) -> str:
    m = re.search(r"Общая площадь\s*\n\s*([\d\s,\.]+\s*м²)", text)
    return _clean(m.group(1)) if m else ""


def _extract_year(text: str) -> str:
    m = re.search(r"Год постройки\s*\n\s*(\d{4})", text)
    if m:
        return m.group(1)
    m = re.search(r"Готовность в (\d{4}) году", text, re.IGNORECASE)
    return m.group(1) if m else ""


def _extract_floors(text: str) -> str:
    m = re.search(r"Этажность\s*\n\s*(\d+)\s*этаж", text)
    return f"{m.group(1)} этажей" if m else ""


def _extract_price(text: str) -> str:
    """Цена за м² — только у продаваемых объектов."""
    m = re.search(r"от\s+([\d\s]+)\s+до\s+([\d\s]+)\s*₽\s*за\s*м²", text)
    if m:
        return f"от {_clean(m.group(1))} до {_clean(m.group(2))} ₽/м²"
    m = re.search(r"от\s+([\d\s]+₽)\s*за\s*м²", text)
    return f"от {_clean(m.group(1))}/м²" if m else ""


def _extract_metro(text: str) -> str:
    stations = re.findall(r"([\w\s\-]{3,35}?),\s*(\d+)\s*минут[аы]?\s*(пешком|на транспорте)", text)
    if stations:
        return "; ".join(f"{_clean(s[0])}, {s[1]} мин. {s[2]}" for s in stations[:3])
    return ""


def _extract_parking(text: str) -> str:
    """Ищем последнее вхождение блока Парковка — оно содержит тип (Подземная/Наземная),
    а не первое которое может идти рядом с ценами."""
    matches = list(re.finditer(r"Парковка\n", text))
    if not matches:
        return ""
    start = matches[-1].end()
    block = text[start: start + 400]
    end_m = re.search(r"\nИнфраструктура|\nТехнические|\nДоступ в здание|\nСообщить", block)
    if end_m:
        block = block[:end_m.start()]
    _PARKING_NOISE = re.compile(r"стоимость|офисы|официальный|показать|вход|₽", re.IGNORECASE)
    lines = [_clean(l) for l in block.splitlines()
             if 2 < len(_clean(l)) < 80 and not _PARKING_NOISE.search(_clean(l))]
    return "; ".join(lines[:4])


def _extract_infrastructure(text: str) -> str:
    m = re.search(
        r"Инфраструктура\n(.*?)(?:Арендаторы|Технические характеристики|Доступ в здание|Ворота|Сообщить|$)",
        text, re.DOTALL
    )
    if not m:
        return ""
    items = [_clean(l) for l in m.group(1).splitlines() if 2 < len(_clean(l)) < 50]
    return "; ".join(items[:10])


def _extract_tech_specs(text: str) -> str:
    """
    Технические характеристики — потолки, полы, ворота, сетка колонн и т.п.
    Кладём в видовые_паркинг (колонка L) вместе с парковкой.
    """
    m = re.search(
        r"Технические характеристики\n([\s\S]{0,800}?)(?:Сообщить об ошибке|ЦИАН —|$)",
        text
    )
    if not m:
        return ""
    lines = [_clean(l) for l in m.group(1).splitlines() if _clean(l)]
    pairs = []
    _VALUE_WORDS = {"нет", "да", "есть", "вторая", "первая", "третья"}
    i = 0
    while i < len(lines) - 1:
        key, val = lines[i], lines[i + 1]
        is_key = (len(key) > 4 and not re.match(r"^\d", key)
                  and len(key) < 60 and key.lower() not in _VALUE_WORDS)
        if is_key:
            pairs.append(f"{key}: {val}")
            i += 2
        else:
            i += 1
    return "; ".join(pairs[:10])


def _extract_representative(text: str) -> str:
    """Официальный представитель = управляющая компания / застройщик."""
    # Между заголовком и именем бывает пустая строка " \n"
    m = re.search(r"Официальный представитель\s*\n[\s]*([^\n]{3,80})", text)
    if m:
        val = _clean(m.group(1))
        # Отсекаем служебный текст типа "Хотите стать официальным"
        if "хотите" not in val.lower():
            return val
    return ""


def _extract_description(text: str) -> str:
    m = re.search(
        r"Про [\w\s\-]+\n([\s\S]{0,800}?)(?:Показать еще|Класс|Общая площадь|$)",
        text
    )
    if not m:
        return ""
    return _clean(m.group(1))[:300]


def parse_commercial_page(text: str, project_name: str, циан_url: str, сайт_url: str = "") -> dict:
    """Парсит innerText страницы коммерческого объекта на ЦИАН."""
    text = text.replace("\xa0", " ")  # неразрывный пробел → обычный
    parking = _extract_parking(text)
    tech = _extract_tech_specs(text)
    area = _extract_area(text)
    floors = _extract_floors(text)

    видовые_parts = list(filter(None, [
        parking,
        tech,
        f"Площадь: {area}" if area else "",
        f"Этажей: {floors}" if floors else "",
    ]))
    видовые = "; ".join(видовые_parts)

    return {
        "проект":          project_name,
        "циан_url":        циан_url,
        "сайт_url":        сайт_url,
        "застройщик":      _extract_representative(text),
        "рассрочка":       "",
        "ипотека":         "",
        "наличие_лотов":   "Есть предложения" if re.search(r"Предложения|В продаже", text, re.IGNORECASE) else "",
        "этажность":       floors,
        "цены":            _extract_price(text),
        "срок_сдачи":      _extract_year(text),
        "инфраструктура":  _extract_infrastructure(text),
        "видовые_паркинг": видовые,
        "метро":           _extract_metro(text),
        "статус_дома":     _extract_class(text),
        "акции":           "",
        "утп":             "",
        "комментарии":     _extract_description(text),
    }
