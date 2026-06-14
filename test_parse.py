"""Тест парсера на сохранённом debug.html (без браузера)."""
import sys
sys.path.insert(0, ".")
import cian_parser

with open("debug.html", encoding="utf-8") as f:
    html = f.read()

data = cian_parser.parse_cian_page(html, "VERY на Ботанической", "https://zhk-very-i.cian.ru/")
for k, v in data.items():
    print(f"  {k:25s}: {str(v)[:100]}")
