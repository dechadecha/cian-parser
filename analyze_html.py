from bs4 import BeautifulSoup
import re

with open("debug.html", encoding="utf-8") as f:
    html = f.read()

soup = BeautifulSoup(html, "html.parser")

print("=== data-name elements ===")
for el in soup.find_all(attrs={"data-name": True}):
    txt = el.get_text(" ", strip=True)[:80]
    if txt:
        print(f"  [{el['data-name']}] {txt}")

print("\n=== PRICE blocks ===")
for el in soup.find_all(string=re.compile(r"[₽]|млн|тыс.*руб", re.I)):
    p = el.parent
    print(f"  {p.name} | cls={str(p.get('class',''))[:70]} | {el.strip()[:60]}")

print("\n=== DEVELOPER ===")
for el in soup.find_all(string=re.compile(r"застройщик", re.I)):
    p = el.parent
    nxt = p.find_next_sibling()
    print(f"  label={el.strip()!r} | next={nxt.get_text()[:80] if nxt else '-'}")

print("\n=== DEADLINE ===")
for el in soup.find_all(string=re.compile(r"срок|сдача|ввод в эксплуат", re.I)):
    p = el.parent
    nxt = p.find_next_sibling()
    print(f"  label={el.strip()!r} | next={nxt.get_text()[:80] if nxt else '-'}")
