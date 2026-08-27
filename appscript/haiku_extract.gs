// ═══════════════════════════════════════════════════════════════
//  Gemini Web App — разбор сырых текстов сайтов застройщиков
//
//  Деплой: Развернуть → Новое развёртывание → Тип: Веб-приложение
//          Выполнять как: Я
//          Доступ: Все
//  После деплоя скопировать URL и вписать в .env: LLM_WEBAPP_URL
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
var LLM_SECRET    = _HP.getProperty('SERVER_SECRET') || '';
var LEGACY_SECRET = '';
var LLM_MODEL = _HP.getProperty('GEMINI_MODEL') || 'gemini-3.6-flash';
var LLM_BATCH = parseInt(_HP.getProperty('LLM_BATCH') || '20', 10);

// Дневной потолок разобранных проектов — жёсткий лимит расхода GEMINI_API_KEY.
// Старое HAIKU_DAILY_MAX читается только для обратной совместимости.
var LLM_DAILY_MAX = parseInt(_HP.getProperty('LLM_DAILY_MAX') || _HP.getProperty('HAIKU_DAILY_MAX') || '600', 10);


// Возвращает true и резервирует n проектов, если дневной лимит не превышен.
function _dailyQuotaOk(n) {
  var lock = LockService.getScriptLock();
  try { lock.waitLock(5000); } catch (e) { return true; }  // не блокируем при контеншене
  try {
    var today = Utilities.formatDate(new Date(), 'Europe/Moscow', 'yyyy-MM-dd');
    var raw = _HP.getProperty('LLM_COUNTER');
    var c = {};
    try { c = raw ? JSON.parse(raw) : {}; } catch (_) { c = {}; }
    if (c.date !== today) c = { date: today, count: 0 };
    if (c.count + n > LLM_DAILY_MAX) return false;
    c.count += n;
    _HP.setProperty('LLM_COUNTER', JSON.stringify(c));
    return true;
  } finally {
    lock.releaseLock();
  }
}

var LLM_PROMPT = `Ты аналитик рынка недвижимости. Тебе дан сырой текст с сайта жилого комплекса.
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


// Отдельный промпт для АПАРТ-ОТЕЛЕЙ / комплексов апартаментов (не классический ЖК).
// У таких объектов на ЦИАН обычно нет карточки, поэтому весь набор тянем с сайта.
var LLM_PROMPT_APART = `Ты аналитик рынка недвижимости. Дан сырой текст с сайта АПАРТ-ОТЕЛЯ или комплекса апартаментов (это НЕ обычный ЖК). Извлеки поля и верни ТОЛЬКО валидный JSON без markdown-обёртки:

{
  "застройщик": "название девелопера/застройщика как в тексте (напр. «Атлас Девелопмент») — или пусто",
  "ук": "название управляющей компании (УК), если указана — ТОЛЬКО название, без слов «управляющая компания» — или пусто",
  "тип": "тип объекта одной фразой: апарт-отель / сервисные апартаменты / инвестиционные апартаменты + класс (премиум/бизнес/элитный) как в тексте",
  "лоты": "число номеров/юнитов и их форматы: напр. «272 номера; юниты Superior/DeLuxe/Lux 24–196,5 м²»; площади если есть — или пусто",
  "этажность": "этажность и число корпусов: напр. «6 этажей, 7 корпусов» — или пусто",
  "цена": "цена: «от X млн ₽», ₽/м² если есть — или пусто",
  "срок": "срок сдачи, либо «сдан» с датой ввода в эксплуатацию как в тексте — или пусто",
  "доходность": "инвестиционные параметры сдачи в аренду: схема дохода (напр. 60/40, 60% собственнику), ADR, загрузка, окупаемость, гарантированный доход — всё что есть — или пусто",
  "отделка": "отделка/меблировка: с отделкой, с мебелью, умный дом, панорамное остекление — или пусто",
  "инфраструктура": "крупные объекты комплекса: термальный/СПА-комплекс (с площадью), бассейны, рестораны, лобби, ski in/out — или пусто",
  "локация": "расположение и удалённость до ключевых точек: до моря/пляжа/набережной/подъёмника/центра в минутах или метрах как в тексте (напр. «500 м до моря; у канатной дороги; Роза Плато 1100 м») — или пусто",
  "видовые": "видовые характеристики: панорамные окна, балконы-террасы, вид на море/горы — или пусто",
  "статус": "признаки закрытости/клубности: закрытый клуб, бутик-формат, приватность, охрана — или пусто",
  "акции": "скидки/спецпредложения/рассрочка если есть — или пусто"
}

Правила:
- Поля, которых нет в тексте — строго пустая строка "".
- Не придумывай то, чего нет в тексте.
- Пиши по-русски полными фразами из текста, не сжимай до одного слова.
- «доходность» — это про инвестиционный доход апартаментов (сдача в аренду через УК), НЕ про ипотеку заёмщика.`;


function doPost(e) {
  try {
    var body = JSON.parse(e.postData.contents);

    if (!LLM_SECRET || (body.secret !== LLM_SECRET && (!LEGACY_SECRET || body.secret !== LEGACY_SECRET))) {
      return _jsonResp(403, { error: 'forbidden' });
    }

    var projects = body.projects || [];
    if (!projects.length) {
      return _jsonResp(200, { results: [] });
    }

    var apiKey = _HP.getProperty('GEMINI_API_KEY');
    if (!apiKey) {
      return _jsonResp(500, { error: 'GEMINI_API_KEY not set in Script Properties' });
    }

    var batch = projects.slice(0, LLM_BATCH);

    // Дневной лимит: жёсткий потолок расхода токенов.
    if (!_dailyQuotaOk(batch.length)) {
      return _jsonResp(429, { error: 'daily quota exceeded', limit: LLM_DAILY_MAX });
    }

    var results = [];
    var usage = { input: 0, output: 0 };

    for (var i = 0; i < batch.length; i++) {
      var proj = batch[i];
      var extracted = _callGemini(apiKey, proj.name, proj.raw_site || '', proj.apart);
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
      remaining: Math.max(0, projects.length - LLM_BATCH),
      usage: usage,
    });

  } catch (err) {
    return _jsonResp(500, { error: err.message });
  }
}


function _callGemini(apiKey, projectName, rawText, apart) {
  if (!rawText || rawText.length < 100) {
    return {};
  }

  var userMsg = 'Проект: ' + projectName + '\n\nТекст сайта:\n' + rawText.slice(0, 6000);

  var keys = apart
    ? ['застройщик','ук','тип','лоты','этажность','цена','срок','доходность','отделка','инфраструктура','локация','видовые','статус','акции']
    : ['видовые','технические','паркинг','инфраструктура','метро','статус','акции','отделка','планировки'];
  var properties = {};
  keys.forEach(function(key) { properties[key] = { type: 'STRING' }; });
  var payload = {
    systemInstruction: { parts: [{ text: apart ? LLM_PROMPT_APART : LLM_PROMPT }] },
    contents: [{ role: 'user', parts: [{ text: userMsg }] }],
    generationConfig: {
      maxOutputTokens: 4000,
      thinkingConfig: { thinkingLevel: 'minimal' },
      responseMimeType: 'application/json',
      responseSchema: { type: 'OBJECT', properties: properties, required: keys }
    }
  };

  var url = 'https://generativelanguage.googleapis.com/v1beta/models/' +
    encodeURIComponent(LLM_MODEL) + ':generateContent';
  var resp;
  for (var attempt = 0; attempt < 3; attempt++) {
    resp = UrlFetchApp.fetch(url, {
      method: 'post',
      contentType: 'application/json',
      headers: { 'x-goog-api-key': apiKey },
      payload: JSON.stringify(payload),
      muteHttpExceptions: true
    });
    var code = resp.getResponseCode();
    if (code === 200) break;
    if (code !== 429 && code < 500) break;
    Utilities.sleep((attempt + 1) * 3000);
  }

  if (resp.getResponseCode() !== 200) {
    return {
      error: 'Gemini API ' + resp.getResponseCode(),
      details: resp.getContentText().slice(0, 800),
      model: LLM_MODEL
    };
  }

  try {
    var full = JSON.parse(resp.getContentText());
    var content = full.candidates[0].content.parts[0].text.trim();
    // убираем возможный ```json ... ``` если модель всё же обернула
    content = content.replace(/^```json\s*/i, '').replace(/```\s*$/, '').trim();
    var parsed = JSON.parse(content);
    // реальный расход токенов из ответа API
    var usage = full.usageMetadata || {};
    parsed._usage = {
      input: usage.promptTokenCount || 0,
      output: usage.candidatesTokenCount || 0
    };
    return parsed;
  } catch (err) {
    var candidate = full && (full.candidates || [])[0] || {};
    return {
      error: 'Gemini parse error: ' + err.message,
      finishReason: candidate.finishReason || '',
      raw: content ? content.slice(0, 800) : ''
    };
  }
}


function _jsonResp(code, data) {
  var out = ContentService.createTextOutput(JSON.stringify(data));
  out.setMimeType(ContentService.MimeType.JSON);
  return out;
}


// ── Тест из редактора (запусти вручную, проверь логи) ──────────
function testGemini() {
  var apiKey = PropertiesService.getScriptProperties().getProperty('GEMINI_API_KEY');
  var result = _callGemini(apiKey, 'Тестовый ЖК',
    'ЖК бизнес-класса с панорамными видами. Подземный паркинг на 200 машин с зарядками для электромобилей. ' +
    'Фитнес-центр, бассейн, СПА. Двор без машин, консьерж. Отделка white box, пакет "Классик" с мебелью. ' +
    'Скидка 5% при 100% оплате. Квартиры сдаются с вентиляцией и тёплым полом.');
  Logger.log(JSON.stringify(result, null, 2));
}


// Показывает модели, реально доступные текущему GEMINI_API_KEY.
function testGeminiModels() {
  var apiKey = PropertiesService.getScriptProperties().getProperty('GEMINI_API_KEY');
  var resp = UrlFetchApp.fetch('https://generativelanguage.googleapis.com/v1beta/models', {
    method: 'get',
    headers: { 'x-goog-api-key': apiKey },
    muteHttpExceptions: true
  });
  Logger.log('HTTP ' + resp.getResponseCode());
  if (resp.getResponseCode() !== 200) {
    Logger.log(resp.getContentText());
    return;
  }
  var data = JSON.parse(resp.getContentText());
  var names = (data.models || []).filter(function(model) {
    return (model.supportedGenerationMethods || []).indexOf('generateContent') >= 0;
  }).map(function(model) {
    return model.name.replace(/^models\//, '');
  });
  Logger.log('GEMINI_MODEL property: ' + (PropertiesService.getScriptProperties().getProperty('GEMINI_MODEL') || '(не задано)'));
  Logger.log('Доступные generateContent-модели:\n' + names.join('\n'));
}
