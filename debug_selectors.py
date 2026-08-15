"""
Скрипт для анализа HTML страницы ЦИАН и подбора селекторов.
Сохраняет HTML в файл, затем анализирует.
"""
import sys
import re
import time
from bs4 import BeautifulSoup

import browser

URL = "https://zhk-primer-i.cian.ru/"
HTML_FILE = "debug_example.html"


def fetch_and_save():
    print(f"Загружаем {URL} ...")
    html = browser.fetch_page_sync(URL)
    with open(HTML_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Сохранено {len(html)} байт -> {HTML_FILE}")
    return html


def analyze(html: str):
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ")

    print("\n=== ЦЕНА ===")
    # Ищем теги с ценой по тексту
    for tag in soup.find_all(string=re.compile(r"[₽]|млн\s*руб", re.I)):
        p = tag.parent
        classes = " ".join(p.get("class", []))
        print(f"  tag={p.name} class={classes[:80]!r}  text={tag.strip()[:60]!r}")

    print("\n=== ЗАСТРОЙЩИК ===")
    for tag in soup.find_all(string=re.compile(r"застройщик", re.I)):
        p = tag.parent
        nxt = p.find_next_sibling()
        print(f"  label={tag.strip()!r}  next={nxt.get_text()[:60] if nxt else '—'!r}")

    print("\n=== СРОК СДАЧИ ===")
    for tag in soup.find_all(string=re.compile(r"срок|сдача|ввод", re.I)):
        p = tag.parent
        nxt = p.find_next_sibling()
        print(f"  label={tag.strip()!r}  next={nxt.get_text()[:60] if nxt else '—'!r}")

    print("\n=== МЕТРО ===")
    for tag in soup.find_all(string=re.compile(r"мин\.|мин пешком|метро", re.I)):
        p = tag.parent
        print(f"  text={tag.strip()[:80]!r}  class={' '.join(p.get('class', []))[:60]!r}")

    print("\n=== data-name атрибуты ===")
    for el in soup.find_all(attrs={"data-name": True}):
        print(f"  data-name={el['data-name']!r}  tag={el.name}")


if __name__ == "__main__":
    if "--load" in sys.argv:
        html = fetch_and_save()
    else:
        try:
            with open(HTML_FILE, encoding="utf-8") as f:
                html = f.read()
            print(f"Читаем из кэша {HTML_FILE} ({len(html)} байт)")
        except FileNotFoundError:
            html = fetch_and_save()

    analyze(html)
