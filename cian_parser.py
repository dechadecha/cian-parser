"""
Парсер страниц ЖК на ЦИАН.
Использует data-name атрибуты — стабильнее CSS-классов.
"""

import re
from bs4 import BeautifulSoup
import site_parser


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _dn(soup, name: str) -> str:
    el = soup.find(attrs={"data-name": name})
    return _clean(el.get_text(" ")) if el else ""


def _dn_all(soup, name: str) -> list[str]:
    return [_clean(el.get_text(" ")) for el in soup.find_all(attrs={"data-name": name})]


def _extract_mortgage_rate(soup) -> str:
    """Минимальная ставка ипотеки из калькулятора."""
    # [OfferCard] "Абсолют Банк Семейная 5,75% от 29 120 ₽"
    rates = []
    for card in soup.find_all(attrs={"data-name": "OfferCard"}):
        text = _clean(card.get_text(" "))
        m = re.search(r"(\d+[,\.]\d+)\s*%", text)
        if m:
            try:
                rates.append(float(m.group(1).replace(",", ".")))
            except ValueError:
                pass
    if rates:
        return f"от {min(rates):.2f}%".replace(".", ",")
    return ""


def _extract_рассрочка(promo_items: list[str]) -> str:
    """Условия рассрочки из акций."""
    found = []
    for item in promo_items:
        if "рассрочк" in item.lower():
            found.append(item)
    return "; ".join(found[:3])


def _extract_лоты(soup) -> str:
    """Детализация лотов по типам комнат."""
    # [OffersRow] "Студии От 26 м² 16,3–19,7 млн ₽ 20 предложений"
    rows = _dn_all(soup, "OffersRow")
    result = []
    for row in rows:
        # Убираем хвост "Студия Корпус 4 4 кв. 2027 26,2 м² 16,87 млн ₽..."
        # Оставляем только первую строку типа комнат
        m = re.match(
            r"(Студи\w+|[1-5]-комнатн\w+|Апартамент\w*)\s+"
            r"[Оо]т\s+([\d,]+\s*м²)\s+([\d,–\s]+млн\s*₽)\s+(\d+)\s*предложени",
            row
        )
        if m:
            result.append(f"{m.group(1)} от {m.group(2)}, {m.group(3)}, {m.group(4)} шт.")
        else:
            # fallback: берём первые 80 символов строки
            short = row.split("  ")[0][:80]
            if any(k in short for k in ["Студи", "комнатн", "Апарт"]):
                result.append(short)
    return "\n".join(result[:5])


def _extract_этажность(soup) -> str:
    """Этажность + корпуса + очереди из SpecificationsSeoTable."""
    spec = _dn(soup, "TitleValueList") or _dn(soup, "SpecificationsSeoTable")

    этажность = ""
    m = re.search(r"Этажность\s+([\d–\-]+)", spec)
    if m:
        этажность = f"Этажность {m.group(1)}"

    корпуса = ""
    m = re.search(r"Корпуса\s+(\d+)", spec)
    if m:
        корпуса = f"{m.group(1)} корпусов"

    очереди = ""
    m = re.search(r"Очередей?\s+(\d+)", spec)
    if m:
        очереди = f"{m.group(1)} очереди"

    parts = [p for p in [этажность, корпуса, очереди] if p]
    return ", ".join(parts)


_PROMO_NOISE = re.compile(
    r"цены (выросли|снизились|не изменились)|в среднем продаётся|за полгода|за год|"
    r"позвоните застройщику|он расскажет",
    re.IGNORECASE,
)

_TERRITORY_KEYWORDS = [
    "детские площадки", "спортивные площадки", "места для отдыха",
    "супермаркет", "рестораны", "коммерческие объекты", "детский сад",
    "школа", "фитнес", "бассейн", "консьерж", "кладовые", "коворкинг",
]


def _extract_territory_objects(text: str) -> str:
    """Объекты на территории ЖК — список инфраструктуры из текстового блока."""
    m = re.search(r"Объекты на территории жилого комплекса\s+(.{0,400}?)(?:Спросите у застройщика|$)", text)
    chunk = m.group(1) if m else ""
    found = [kw.capitalize() for kw in _TERRITORY_KEYWORDS if kw in chunk.lower()]
    return "; ".join(found[:10])


def _extract_parking_detail(text: str) -> str:
    """Тип паркинга из текстового блока: 'Парковка Подземная, гостевая'."""
    m = re.search(r"Парковка\s+([^\n]{3,60}?)(?:\s+Сдача|\s+Все характеристики|\s+Спросите|$)", text)
    if m:
        val = _clean(m.group(1))
        if val and val.lower() != "парковка":
            return val
    return ""


def _extract_tech_specs(text: str) -> str:
    """Тип дома, потолки, лифты, отделка — из блока характеристик."""
    parts = []
    m = re.search(r"Тип дома\s+([\w\-]+(?:\s*-\s*\w+)?)", text)
    if m and "дом" not in m.group(1).lower():
        parts.append(f"Тип дома: {m.group(1)}")
    m = re.search(r"Потолки\s+([\d,]+\s*м)", text)
    if m:
        parts.append(f"Потолки: {m.group(1)}")
    m = re.search(r"Кол-во лифтов\s+(\d+)", text)
    if m:
        parts.append(f"Лифтов: {m.group(1)}")
    m = re.search(r"Отделка\s+((?:Без отделки|С отделкой|Чистовая|Предчистовая|White box|Черновая)[^А-Я]{0,20})", text, re.IGNORECASE)
    if m:
        parts.append(f"Отделка: {_clean(m.group(1))}")
    return "; ".join(parts)


def _extract_price_analytics(text: str) -> str:
    """Аналитика ЦИАН: средние цены, динамика, темп продаж."""
    parts = []
    m = re.search(r"Средняя цена за квартиру\s+([\d,]+\s*млн\s*₽)", text)
    if m:
        parts.append(f"Ср. за квартиру: {m.group(1)}")
    m = re.search(r"Средняя цена м²\s+([\d\s]+₽/м²)", text)
    if m:
        parts.append(f"Ср. м²: {_clean(m.group(1))}")
    m = re.search(r"Изменение цены м² за полгода\s+([\-+]?[\d,]+%)", text)
    if m:
        parts.append(f"Изм. м² за полгода: {m.group(1)}")
    elif (m := re.search(r"Цены (выросли|снизились) на ([\d,]+%)\s*за полгода", text)):
        sign = "+" if m.group(1) == "выросли" else "-"
        parts.append(f"Цены за полгода: {sign}{m.group(2)}")
    m = re.search(r"продаётся\s+(\d+)\s+квартир\w*\s+в\s+месяц", text)
    if m:
        parts.append(f"Темп продаж: ~{m.group(1)} кв./мес")
    return "; ".join(parts)


def _extract_lot_totals(text: str) -> str:
    """Итоги: всего квартир в ЖК, от застройщика, от агентов."""
    parts = []
    m = re.search(r"Всего\s+(\d+)\s+кв\.?\s*(?:и апарт\.?)?\s*в ЖК", text)
    if m:
        parts.append(f"Всего в ЖК: {m.group(1)}")
    m = re.search(r"(\d+)\s+квартир от застройщика", text)
    if m:
        parts.append(f"От застройщика: {m.group(1)}")
    m = re.search(r"(\d+)\s+кв\.?\s*(?:и апарт\.?)?\s*продают\s+агенты", text)
    if m:
        parts.append(f"От агентов/собств.: {m.group(1)}")
    return "; ".join(parts)


def _extract_queue_deadlines(text: str) -> str:
    """Сроки сдачи по корпусам: 'Корпус 1 Сдан в 3 кв. 2024'."""
    pairs = re.findall(r"Корпус\s+(\d+)\s+(Сдан[а]?(?:\s+в)?|Сдача в)\s+(\d\s*кв\.\s*\d{4})", text)
    if not pairs:
        return ""
    seen, items = set(), []
    for num, status, date in pairs:
        key = f"{num}_{date}"
        if key in seen:
            continue
        seen.add(key)
        verb = "сдан" if "Сдан" in status else "сдача"
        items.append(f"корп.{num} {verb} {_clean(date)}")
    return "; ".join(items[:8])


def _extract_reliability(text: str) -> str:
    """Эскроу / не банкрот — аргументы надёжности (без 'проверено наш.дом.рф')."""
    flags = []
    if re.search(r"Эскроу-счета во всех корпусах", text, re.IGNORECASE):
        flags.append("Эскроу во всех корпусах")
    elif re.search(r"[Ээ]скроу", text):
        flags.append("Эскроу")
    if re.search(r"[Зз]астройщик не банкрот", text):
        flags.append("Не банкрот")
    return "; ".join(flags)


def _plural_dom(n: int) -> str:
    if 11 <= n % 100 <= 14:
        return "домов"
    if n % 10 == 1:
        return "дом"
    if 2 <= n % 10 <= 4:
        return "дома"
    return "домов"


def _extract_developer_profile(text: str) -> str:
    """Портрет застройщика: стаж, сдано, строит, рейтинг."""
    parts = []
    m = re.search(r"Работает с\s+(\d{4})(?:\s+года)?", text)
    if m:
        parts.append(f"с {m.group(1)} г.")
    m = re.search(r"Сдал\s+(\d+)\s+дом\w*\s+в\s+(\d+)\s+ЖК", text)
    if m:
        n = int(m.group(1))
        parts.append(f"сдал {n} {_plural_dom(n)} в {m.group(2)} ЖК")
    m = re.search(r"Строит\s+(\d+)\s+дом\w*\s+в\s+(\d+)\s+ЖК", text)
    if m:
        n = int(m.group(1))
        parts.append(f"строит {n} {_plural_dom(n)} в {m.group(2)} ЖК")
    m = re.search(r"([\d],[\d])\s+Надежный", text)
    if m:
        parts.append(f"рейтинг {m.group(1)}")
    return ", ".join(parts)


def _extract_closed_status(text: str) -> str:
    """Признаки клубного дома / закрытой территории."""
    flags = []
    if re.search(r"закрыт(ая|ой)\s+территор", text, re.IGNORECASE):
        flags.append("Закрытая территория")
    if re.search(r"клубн(ый|ого)\s+дом", text, re.IGNORECASE):
        flags.append("Клубный дом")
    return "; ".join(flags)


def _extract_акции(promo_items: list[str], promo_block: str) -> str:
    """Акции и скидки, без рассрочки и без статистики ЦИАН."""
    found = [
        p for p in promo_items
        if p and "рассрочк" not in p.lower() and not _PROMO_NOISE.search(p)
    ]
    if found:
        return "; ".join(found[:8])
    # fallback: только если явно упоминается скидка/акция
    if promo_block and re.search(r"скид|акци|выгод", promo_block, re.I):
        clean = _PROMO_NOISE.sub("", promo_block).strip()
        return clean[:200]
    return ""


def parse_cian_page(html: str, project_name: str, циан_url: str, сайт_url: str = "") -> dict:
    soup = BeautifulSoup(html, "html.parser")

    full_text = soup.get_text(" ")

    # ── Цена (одно поле) ───────────────────────────────────────────────────
    price_block = _dn(soup, "Price")
    # "16,34–74,25 млн ₽ 452 300–710 000 ₽/м²"
    цены = _clean(price_block)
    # Аналитика ЦИАН (ср. цены, динамика, темп продаж) — с отступом от основной цены
    analytics = _extract_price_analytics(full_text)
    if analytics:
        цены = f"{цены}\n\n{analytics}" if цены else analytics

    # ── Застройщик ────────────────────────────────────────────────────────
    # Новая разметка ЦИАН: BuilderLink (чистое имя «ГК ФСК») / BuilderItem /
    # Builder. Старая: BasicInfoLink / BuilderInfoItem. Пробуем все.
    застройщик = _dn(soup, "BuilderLink") or _dn(soup, "BasicInfoLink")
    if not застройщик:
        bi = _dn(soup, "BuilderItem") or _dn(soup, "BuilderInfoItem") or _dn(soup, "Builder")
        bi = re.sub(r"^Застройщик\s*", "", bi).strip()
        # «ГК ФСК Строит 84 дома…» / «ГК ФСК 4,4 Надежный…» → имя до метрик/рейтинга
        m = re.match(r"(.+?)\s+(?:Строит|Сдал|Работает|Надежный|\d[,.]\d)", bi)
        застройщик = (m.group(1) if m else bi).strip()

    # ── Срок сдачи ────────────────────────────────────────────────────────
    срок_сдачи = ""
    for item in _dn_all(soup, "SimpleInfoItem"):
        if item.lower().startswith("сдача"):
            срок_сдачи = re.sub(r"^Сдача\s*", "", item).strip()
            break
    if not срок_сдачи:
        spec = _dn(soup, "SpecificationsSeoTable")
        m = re.search(r"Сдача\s+([\d–\-]+)", spec)
        if m:
            срок_сдачи = m.group(1)
    # Детализация по корпусам/очередям
    queues = _extract_queue_deadlines(full_text)
    if queues:
        срок_сдачи = f"{срок_сдачи}\n{queues}" if срок_сдачи else queues

    # ── Класс / статус ────────────────────────────────────────────────────
    статус_дома = ""
    for item in _dn_all(soup, "SimpleInfoItem"):
        if item.lower().startswith("класс"):
            статус_дома = re.sub(r"^Класс\s*", "", item).strip()
            break

    # ── Метро + время ─────────────────────────────────────────────────────
    # ЦИАН кладёт время в адресную строку: "м. Владыкино 17 мин."
    метро = ""
    m = re.search(r"м\.\s*([\w\s\-]{3,30}?)\s+(\d+)\s*мин", full_text)
    if m:
        station = _clean(m.group(1)).rstrip(",—–-").strip()
        mins = m.group(2)
        ctx = full_text[m.start():m.end() + 30].lower()
        if "пеш" in ctx:
            метро = f"{station}, {mins} мин. пешком"
        else:
            метро = f"{station}, {mins} мин."
    # Fallback: название станции из SimpleInfoItem
    if not метро:
        for item in _dn_all(soup, "SimpleInfoItem"):
            if item.lower().startswith("метро"):
                метро = re.sub(r"^Метро\s*", "", item).strip()
                break

    # ── Наличие лотов (детализированно) ───────────────────────────────────
    наличие_лотов = _extract_лоты(soup)
    if not наличие_лотов:
        header = _dn(soup, "OffersHeader")
        m = re.search(r"(\d+)\s*(?:квартир|лот)", header)
        наличие_лотов = f"{m.group(1)} квартир" if m else ""
    # Итоги: всего в ЖК / от застройщика / от агентов
    lot_totals = _extract_lot_totals(full_text)
    if lot_totals:
        наличие_лотов = f"{наличие_лотов}\n{lot_totals}" if наличие_лотов else lot_totals

    # ── Этажность + корпуса ───────────────────────────────────────────────
    этажность = _extract_этажность(soup)

    # ── Акции ─────────────────────────────────────────────────────────────
    promo_items = _dn_all(soup, "PromoItem")
    promo_block = _dn(soup, "Promo")

    # ── Рассрочка (условия) ───────────────────────────────────────────────
    рассрочка = _extract_рассрочка(promo_items)
    if not рассрочка:
        # ищем в тексте акций
        for item in promo_items:
            if "рассрочк" in item.lower():
                рассрочка = item
                break

    # ── Ипотека (ставка) ──────────────────────────────────────────────────
    ипотека = _extract_mortgage_rate(soup)
    if not ипотека and "ипотек" in _dn(soup, "Main").lower():
        ипотека = "Да"

    # ── Акции (без рассрочки) ─────────────────────────────────────────────
    акции = _extract_акции(promo_items, promo_block)

    # ── Инфраструктура ────────────────────────────────────────────────────
    # Заголовки фотоальбомов ЦИАН («Особенности комплекса») выглядят как
    # AdvantageItem, но инфраструктурой не являются — фильтруем.
    _ALBUM_TITLES = {
        "отделка", "парковка", "внутренний двор", "парки", "архитектура",
        "входная группа", "лифт", "лобби", "фасад", "благоустройство",
        "генплан", "ход строительства", "детская площадка",
    }
    advantages = [a for a in _dn_all(soup, "AdvantageItem")
                  if a.lower().strip() not in _ALBUM_TITLES]
    территория = _extract_territory_objects(full_text)
    инфраструктура = site_parser.merge_infra("; ".join(advantages), территория)

    # ── Паркинг / видовые ─────────────────────────────────────────────────
    видовые_паркинг = ""
    for d in _dn_all(soup, "DetailedSpecifications"):
        if "паркинг" in d.lower() or "парковк" in d.lower():
            видовые_паркинг = site_parser.format_parking(d[:150])
            break
    if not видовые_паркинг:
        видовые_паркинг = site_parser.format_parking(_extract_parking_detail(full_text))
    # Тех.характеристики: тип дома, потолки, лифты, отделка
    tech = _extract_tech_specs(full_text)
    if tech:
        видовые_паркинг = f"{видовые_паркинг}; {tech}" if видовые_паркинг else tech

    # ── Закрытая территория / клубный дом — дописываем к классу ────────────
    closed_status = _extract_closed_status(full_text)
    if closed_status:
        статус_дома = "; ".join(filter(None, [статус_дома, closed_status]))
    # Надёжность: эскроу / не банкрот
    reliability = _extract_reliability(full_text)
    if reliability:
        статус_дома = "; ".join(filter(None, [статус_дома, reliability]))

    # ── Портрет застройщика (стаж, сдано, строит, рейтинг) ────────────────
    profile = _extract_developer_profile(full_text)
    if profile and застройщик:
        застройщик = f"{застройщик} ({profile})"

    # УТП заполняется отдельно через fetch_utp.py (Яндекс реклама)
    утп = ""

    return {
        "проект": project_name,
        "циан_url": циан_url,
        "сайт_url": сайт_url,
        "застройщик": застройщик,
        "рассрочка": рассрочка,
        "ипотека": ипотека,
        "наличие_лотов": наличие_лотов,
        "этажность": этажность,
        "цены": цены,
        "срок_сдачи": срок_сдачи,
        "инфраструктура": инфраструктура,
        "видовые_паркинг": видовые_паркинг,
        "метро": метро,
        "статус_дома": статус_дома,
        "акции": акции,
        "утп": утп,
        "комментарии": "",
    }
