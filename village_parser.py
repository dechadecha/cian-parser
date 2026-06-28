"""
Парсер страниц коттеджных посёлков на ЦИАН.
Страницы SPA — данные берём через innerText (как Яндекс-парсер).
URL-паттерны: /kottedzhnyj-poselok-*/, /zemelnyy-uchastok-*/
"""

import re


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _extract_class(text: str) -> str:
    m = re.search(r"Класс\s*\n\s*([\w\+\-]+)", text)
    return _clean(m.group(1)) if m else ""


def _extract_year(text: str) -> str:
    m = re.search(r"Год сдачи\s*\n\s*(\d{4})", text)
    return m.group(1) if m else ""


def _extract_in_sale(text: str) -> str:
    m_sale = re.search(r"В продаже\s*\n\s*(\d+)", text)
    m_total = re.search(r"Объектов\s*\n\s*(\d+)", text)
    if m_sale:
        total = f"/{m_total.group(1)}" if m_total else ""
        return f"В продаже: {m_sale.group(1)}{total}"
    if m_total:
        return f"Объектов: {m_total.group(1)}"
    return ""


def _extract_prices(text: str) -> str:
    m = re.search(r"от\s+([\d\s]+)\s+до\s+([\d\s]+)\s*₽", text)
    if m:
        lo = re.sub(r"\s", "", m.group(1))
        hi = re.sub(r"\s", "", m.group(2))
        try:
            lo_m = float(lo) / 1_000_000
            hi_m = float(hi) / 1_000_000
            return f"от {lo_m:.1f} до {hi_m:.1f} млн ₽"
        except ValueError:
            return f"от {lo} до {hi} ₽"
    m = re.search(r"от\s+([\d,]+\s*(?:млн\s*)?₽)", text)
    return f"от {_clean(m.group(1))}" if m else ""


def _extract_roads(text: str) -> str:
    """Шоссе + км до МКАД — аналог метро для загородки."""
    roads = re.findall(r"([\w\-]+(?:ское|шоссе)?),\s*(\d+)\s*км до МКАД", text)
    if roads:
        seen, unique = set(), []
        for name, km in roads:
            key = f"{name}_{km}"
            if key not in seen:
                seen.add(key)
                unique.append(f"{name}, {km} км до МКАД")
        return "; ".join(unique[:3])
    return ""


_INFRA_NOISE = re.compile(
    r"^(Школы|Детские сады|Поликлиники|Продукт\.|Кафе|Спутник|Схема|slide\s|Инфраструктура$)",
    re.IGNORECASE,
)


def _extract_infrastructure(text: str) -> str:
    # Берём блок между последним вхождением "Инфраструктура\n" и коммуникациями
    matches = list(re.finditer(r"Инфраструктура\n", text))
    if not matches:
        return ""
    start = matches[-1].end()
    end_m = re.search(r"Канализация:|О коттеджном|О застройщике|Ближайшие КП", text[start:])
    block = text[start: start + end_m.start()] if end_m else text[start: start + 1000]
    items = [_clean(l) for l in block.splitlines()
             if 2 < len(_clean(l)) < 60 and not _INFRA_NOISE.search(_clean(l))]
    return "; ".join(items[:12])


def _extract_utilities(text: str) -> str:
    """Коммуникации: газ, вода, канализация, дороги — идут в видовые."""
    parts = []
    for pattern, label in [
        (r"Канализация:\s*([\w]+)", "Канализация"),
        (r"(Электричество)", None),
        (r"Газ:\s*([\w\s,]+?)(?:\n|$)", "Газ"),
        (r"Дороги:\s*([\w]+)", "Дороги"),
        (r"Водоснабжение:\s*([\w]+)", "Водоснабжение"),
    ]:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            parts.append(m.group(1) if label is None else f"{label}: {_clean(m.group(1))}")
    return "; ".join(parts)


_SLIDE_NOISE = re.compile(r"^slide\s+\d+", re.IGNORECASE)


def _extract_features(text: str) -> str:
    """Особенности из карусели — дедуплицируем повторы и режем мусор."""
    m = re.search(
        r"Чем интересен этот посёлок\?\s*\n(.*?)(?:Объекты в посёлке|На карте|Как узнать|$)",
        text, re.DOTALL
    )
    if not m:
        return ""
    seen, items = set(), []
    for line in m.group(1).splitlines():
        line = _clean(line)
        if line and len(line) > 3 and line not in seen and not _SLIDE_NOISE.match(line):
            seen.add(line)
            items.append(line)
    return "; ".join(items[:8])


def _extract_developer(text: str) -> str:
    # "[Имя]\nЗАСТРОЙЩИК" — [^\n] чтобы не захватывать несколько строк
    m = re.search(r"\n([^\n]{3,80})\n+ЗАСТРОЙЩИК", text)
    if m:
        val = _clean(m.group(1))
        # Отсекаем служебные строки навигации
        if 3 < len(val) < 80 and "описание" not in val.lower() and "посёлка" not in val.lower():
            return val
    # "«Группа MDI» — надежный застройщик"
    m = re.search(r"«([^»]{3,60})»\s*[—–\-]\s*(?:надёжный|крупный|девелопер|застройщик)", text, re.IGNORECASE)
    if m:
        return _clean(m.group(1))
    return ""


def _extract_description(text: str) -> str:
    m = re.search(
        r"О коттеджном посёлке\s*\n(.*?)(?:Полное описание|Сайт посёлка|ЗАСТРОЙЩИК|Похожие|$)",
        text, re.DOTALL
    )
    if not m:
        return ""
    return _clean(m.group(1))[:300]


def parse_village_page(text: str, project_name: str, циан_url: str, сайт_url: str = "") -> dict:
    """Парсит innerText страницы КП/участка на ЦИАН."""
    text = text.replace("\xa0", " ")  # неразрывный пробел → обычный
    features = _extract_features(text)
    utilities = _extract_utilities(text)
    видовые = "; ".join(filter(None, [features, utilities]))

    return {
        "проект":          project_name,
        "циан_url":        циан_url,
        "сайт_url":        сайт_url,
        "застройщик":      _extract_developer(text),
        "рассрочка":       "",
        "ипотека":         "Да" if "ипотек" in text.lower() else "",
        "наличие_лотов":   _extract_in_sale(text),
        "этажность":       "",
        "цены":            _extract_prices(text),
        "срок_сдачи":      _extract_year(text),
        "инфраструктура":  _extract_infrastructure(text),
        "видовые_паркинг": видовые,
        "метро":           _extract_roads(text),
        "статус_дома":     _extract_class(text),
        "акции":           "",
        "утп":             "",
        "комментарии":     _extract_description(text),
    }
