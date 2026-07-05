// ═══════════════════════════════════════════════════════════════
//  Haiku Web App — разбор сырых текстов сайтов застройщиков
//
//  Деплой: Развернуть → Новое развёртывание → Тип: Веб-приложение
//          Выполнять как: Я (denis.golub.1995@gmail.com)
//          Доступ: Все
//  После деплоя скопировать URL и вписать в server.py: HAIKU_WEBAPP_URL
//
//  ВПС вызывает POST /exec с JSON:
//    { secret: "<SERVER_SECRET из Script Properties>", projects: [ {name, raw_site}, ... ] }
//  Возвращает:
//    { results: [ {name, видовые, паркинг, инфраструктура, статус, акции, отделка}, ... ] }
// ═══════════════════════════════════════════════════════════════

// Секрет — из Script Properties (ключ SERVER_SECRET). Без Property запросы
// получат forbidden — секрет в коде не хранится.
// LEGACY_SECRET — для безостановочной ротации: на время миграции впиши сюда
// старый секрет, после перевода всех клиентов на новый — верни ''.
var _HP = PropertiesService.getScriptProperties();
var HAIKU_SECRET  = _HP.getProperty('SERVER_SECRET') || '';
var LEGACY_SECRET = '';
var HAIKU_MODEL   = 'claude-haiku-4-5-20251001';
var HAIKU_BATCH   = 40;   // проектов за один вызов Web App
var HAIKU_TIMEOUT = 25;   // секунд на один запрос к Haiku

// Дневной потолок разобранных проектов — жёсткий лимит расхода CLAUDE_API_KEY
// даже при утёкшем секрете. Переопределяется Script Property HAIKU_DAILY_MAX.
var HAIKU_DAILY_MAX = parseInt(_HP.getProperty('HAIKU_DAILY_MAX') || '600', 10);


// Возвращает true и резервирует n проектов, если дневной лимит не превышен.
function _dailyQuotaOk(n) {
  var lock = LockService.getScriptLock();
  try { lock.waitLock(5000); } catch (e) { return true; }  // не блокируем при контеншене
  try {
    var today = Utilities.formatDate(new Date(), 'Europe/Moscow', 'yyyy-MM-dd');
    var raw = _HP.getProperty('HAIKU_COUNTER');
    var c = {};
    try { c = raw ? JSON.parse(raw) : {}; } catch (_) { c = {}; }
    if (c.date !== today) c = { date: today, count: 0 };
    if (c.count + n > HAIKU_DAILY_MAX) return false;
    c.count += n;
    _HP.setProperty('HAIKU_COUNTER', JSON.stringify(c));
    return true;
  } finally {
    lock.releaseLock();
  }
}

var HAIKU_PROMPT = `Ты аналитик рынка недвижимости. Тебе дан сырой текст с сайта жилого комплекса.
Извлеки следующие поля и верни ТОЛЬКО валидный JSON без markdown-обёртки:

{
  "видовые": "видовые и внутренние характеристики дома: панорамные окна (с высотой если указана), видовые квартиры/балконы/террасы, лобби, лаунж-зоны, консьерж, входные группы, лифты, кладовые, СПА/бассейн в доме, эксплуатируемая крыша, умный дом — или пусто",
  "технические": "вентиляция / потолки / остекление / кондиционер / тёплый пол — или пусто",
  "паркинг": "подземный / гостевой / машино-места / зарядки ЭВ / лифт к автомобилю — или пусто",
  "инфраструктура": "крупные объекты территории и окружения: детский сад, школа, парк/прогулочные зоны (с площадью если указана), набережная, коммерция, рестораны, фитнес — только что есть",
  "метро": "станции метро/МЦК с временем и способом (пешком/транспорт), удалённость от ТТК/МКАД — как в тексте, напр. 'м. Владыкино 4 мин пешком; МЦК Окружная 6 мин; 15 минут до ТТК' — или пусто",
  "статус": "класс дома ПОЛНОЙ формулировкой из текста (напр. 'эко-квартал бизнес-класса', а не просто 'бизнес') + признаки закрытости/безопасности: закрытый/приватный двор, видеонаблюдение, контроль доступа, клубный дом — или пусто",
  "акции": "скидка X% (с датой окончания если есть) / выгода X млн / трейд-ин / паркинг в подарок / семейная ипотека и подобное — или пусто",
  "отделка": "ТОЛЬКО если отделка ПРЯМО названа в тексте (слова «отделка», «white box», «чистовая» и т.п.) — процитируй как в тексте; иначе строго пустая строка",
  "планировки": "форматы и особенности планировок если названы: евро-планировки (Евро-2, Евро-3...), студии, мастер-спальни, свободная планировка, высота потолков в квартирах, площади от-до — или пусто"
}

Правила:
- Если поле не упоминается — оставь пустую строку "".
- Не придумывай то, чего нет в тексте.
- Пиши по-русски полными фразами из текста, НЕ сжимай до одного слова: «Эксклюзивные дизайнерские лобби от студии X» лучше чем «лобби».
- В инфраструктуру НЕ перечисляй однотипные площадки (детские/спортивные площадки по отдельности) — обобщай одной фразой.
- «Приватный двор» упоминай в статусе только если в тексте есть явные признаки закрытой территории (контроль доступа, КПП, закрытый двор).`;


function doPost(e) {
  try {
    var body = JSON.parse(e.postData.contents);

    if (!HAIKU_SECRET || (body.secret !== HAIKU_SECRET && (!LEGACY_SECRET || body.secret !== LEGACY_SECRET))) {
      return _jsonResp(403, { error: 'forbidden' });
    }

    var projects = body.projects || [];
    if (!projects.length) {
      return _jsonResp(200, { results: [] });
    }

    var apiKey = _HP.getProperty('CLAUDE_API_KEY');
    if (!apiKey) {
      return _jsonResp(500, { error: 'CLAUDE_API_KEY not set in Script Properties' });
    }

    var batch = projects.slice(0, HAIKU_BATCH);

    // Дневной лимит: жёсткий потолок расхода токенов.
    if (!_dailyQuotaOk(batch.length)) {
      return _jsonResp(429, { error: 'daily quota exceeded', limit: HAIKU_DAILY_MAX });
    }

    var results = [];
    var usage = { input: 0, output: 0 };

    for (var i = 0; i < batch.length; i++) {
      var proj = batch[i];
      var extracted = _callHaiku(apiKey, proj.name, proj.raw_site || '');
      if (extracted._usage) {
        usage.input  += extracted._usage.input  || 0;
        usage.output += extracted._usage.output || 0;
        delete extracted._usage;
      }
      extracted.name = proj.name;
      results.push(extracted);
    }

    return _jsonResp(200, {
      results: results,
      processed: results.length,
      remaining: Math.max(0, projects.length - HAIKU_BATCH),
      usage: usage,
    });

  } catch (err) {
    return _jsonResp(500, { error: err.message });
  }
}


function _callHaiku(apiKey, projectName, rawText) {
  if (!rawText || rawText.length < 100) {
    return { видовые:'', технические:'', паркинг:'', инфраструктура:'', статус:'', акции:'', отделка:'' };
  }

  var userMsg = 'Проект: ' + projectName + '\n\nТекст сайта:\n' + rawText.slice(0, 6000);

  var payload = {
    model: HAIKU_MODEL,
    max_tokens: 1500,
    messages: [{ role: 'user', content: userMsg }],
    system: HAIKU_PROMPT,
  };

  var resp = UrlFetchApp.fetch('https://api.anthropic.com/v1/messages', {
    method: 'post',
    contentType: 'application/json',
    headers: {
      'x-api-key': apiKey,
      'anthropic-version': '2023-06-01',
    },
    payload: JSON.stringify(payload),
    muteHttpExceptions: true,
  });

  if (resp.getResponseCode() !== 200) {
    return { error: 'Haiku API ' + resp.getResponseCode() };
  }

  try {
    var full = JSON.parse(resp.getContentText());
    var content = full.content[0].text.trim();
    // убираем возможный ```json ... ``` если модель всё же обернула
    content = content.replace(/^```json\s*/i, '').replace(/```\s*$/, '').trim();
    var parsed = JSON.parse(content);
    // реальный расход токенов из ответа API
    if (full.usage) {
      parsed._usage = { input: full.usage.input_tokens || 0, output: full.usage.output_tokens || 0 };
    }
    return parsed;
  } catch (_) {
    return { error: 'parse error' };
  }
}


function _jsonResp(code, data) {
  var out = ContentService.createTextOutput(JSON.stringify(data));
  out.setMimeType(ContentService.MimeType.JSON);
  return out;
}


// ── Тест из редактора (запусти вручную, проверь логи) ──────────
function testHaiku() {
  var apiKey = PropertiesService.getScriptProperties().getProperty('CLAUDE_API_KEY');
  var result = _callHaiku(apiKey, 'Тестовый ЖК',
    'ЖК бизнес-класса с панорамными видами. Подземный паркинг на 200 машин с зарядками для электромобилей. ' +
    'Фитнес-центр, бассейн, СПА. Двор без машин, консьерж. Отделка white box, пакет "Классик" с мебелью. ' +
    'Скидка 5% при 100% оплате. Квартиры сдаются с вентиляцией и тёплым полом.');
  Logger.log(JSON.stringify(result, null, 2));
}
