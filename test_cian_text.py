# -*- coding: utf-8 -*-
import re

def _clean(text):
    return re.sub(r"\s+", " ", text).strip()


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


def merge_infra(*values: str) -> str:
    """Мерж списков инфраструктуры с дедупликацией отдельных пунктов, без '|'."""
    seen = []
    seen_lower = set()
    for v in values:
        for item in re.split(r"[;|]", v or ""):
            item = item.strip()
            if item and item.lower() not in seen_lower:
                seen.append(item)
                seen_lower.add(item.lower())
    return "; ".join(seen)


# === ТЕСТЫ ПАРКИНГА ===
tests_parking = [
    "Парковка Подземная Гостевая",
    "Подземная, гостевая",
    "Парковка Подземная",
    "Парковка: Подземная, Гостевая",
]
for t in tests_parking:
    print(f"[{t}] -> {format_parking(t)}")

print()

# === ТЕСТ ДЕДУПЛИКАЦИИ ИНФРАСТРУКТУРЫ ===
chunk1 = "Внутренний двор; Архитектура; Входная группа; Детские площадки; Спортивные площадки; Места для отдыха; Детский сад; Школа"
chunk2 = "Подземный паркинг; Детский сад; Лобби"
chunk3 = "Детский сад; Школа; Бассейн; Кладовые"
print("MERGE:", merge_infra(chunk1, chunk2, chunk3))
