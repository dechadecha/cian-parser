// ═══════════════════════════════════════════════════════════════
//  Haiku Web App — разбор сырых текстов сайтов застройщиков
//
//  Деплой: Развернуть → Новое развёртывание → Тип: Веб-приложение
//          Выполнять как: Я (denis.golub.1995@gmail.com)
//          Доступ: Все
//  После деплоя скопировать URL и вписать в server.py: HAIKU_WEBAPP_URL
//
//  ВПС вызывает POST /exec с JSON:
//    { secret: "serp_trigger_2026", projects: [ {name, raw_site}, ... ] }
//  Возвращает:
//    { results: [ {name, видовые, паркинг, инфраструктура, статус, акции, отделка}, ... ] }
// ═══════════════════════════════════════════════════════════════

var HAIKU_SECRET  = 'serp_trigger_2026';
var HAIKU_MODEL   = 'claude-haiku-4-5-20251001';
var HAIKU_BATCH   = 40;   // проектов за один вызов Web App
var HAIKU_TIMEOUT = 25;   // секунд на один запрос к Haiku

var HAIKU_PROMPT = `Ты аналитик рынка недвижимости. Тебе дан сырой текст с сайта жилого комплекса.
Извлеки следующие поля и верни ТОЛЬКО валидный JSON без markdown-обёртки:

{
  "видовые": "панорамные окна / видовые квартиры / терраса / эркер — или пусто",
  "технические": "вентиляция / потолки / остекление / кондиционер / тёплый пол — или пусто",
  "паркинг": "подземный / гостевой / машино-места / зарядки ЭВ — или пусто",
  "инфраструктура": "через запятую: бассейн, фитнес, СПА, ресторан, детсад, школа, коворкинг, лобби, консьерж, кладовые, двор без машин, набережная — только что есть",
  "статус": "бизнес / премиум / элит / комфорт / комфорт+ / клубный дом — или пусто",
  "акции": "скидка X% / выгода X млн / трейд-ин / паркинг в подарок — или пусто",
  "отделка": "с отделкой / без отделки / white box / чистовая — и название пакета если есть, мебель если указана"
}

Правила:
- Если поле не упоминается — оставь пустую строку "".
- Не придумывай то, чего нет в тексте.
- Пиши по-русски, кратко.`;


function doPost(e) {
  try {
    var body = JSON.parse(e.postData.contents);

    if (body.secret !== HAIKU_SECRET) {
      return _jsonResp(403, { error: 'forbidden' });
    }

    var projects = body.projects || [];
    if (!projects.length) {
      return _jsonResp(200, { results: [] });
    }

    var apiKey = PropertiesService.getScriptProperties().getProperty('CLAUDE_API_KEY');
    if (!apiKey) {
      return _jsonResp(500, { error: 'CLAUDE_API_KEY not set in Script Properties' });
    }

    var results = [];
    var batch = projects.slice(0, HAIKU_BATCH);

    for (var i = 0; i < batch.length; i++) {
      var proj = batch[i];
      var extracted = _callHaiku(apiKey, proj.name, proj.raw_site || '');
      extracted.name = proj.name;
      results.push(extracted);
    }

    return _jsonResp(200, {
      results: results,
      processed: results.length,
      remaining: Math.max(0, projects.length - HAIKU_BATCH),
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
    max_tokens: 512,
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
    var content = JSON.parse(resp.getContentText()).content[0].text.trim();
    // убираем возможный ```json ... ``` если модель всё же обернула
    content = content.replace(/^```json\s*/i, '').replace(/```\s*$/, '').trim();
    return JSON.parse(content);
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
