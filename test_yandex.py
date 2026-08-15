import sys, re
sys.path.insert(0, '/home/kerto/cian_parser')
import browser
from bs4 import BeautifulSoup

for query in ['ЖК Пример Москва', 'ЖК Образец Москва']:
    url = f'https://yandex.ru/search/direct?text={query.replace(" ", "+")}&filters_docs=direct_cm&lr=213'
    print(f'\n=== {query} ===')
    try:
        html = browser.fetch_page_sync(url)
        soup = BeautifulSoup(html, 'html.parser')
        for t in soup(['script','style','noscript']): t.decompose()
        text = re.sub(r'\s+', ' ', soup.get_text()).strip()
        print(f'HTML: {len(html)} байт | Текст: {len(text)} символов')
        print(text[:600])
    except Exception as e:
        print(f'ERROR: {e}')
