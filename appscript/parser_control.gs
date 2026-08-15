// ═══════════════════════════════════════════════════════════════
//  ЦИАН Парсер — управление сбором из Google Sheets  (v2.0)
//  Вся связь с ВПС идёт через UrlFetchApp на стороне сервера Apps
//  Script. Клиентский fetch() из html-диалога к http://ВПС:порт
//  блокируется браузером (mixed-content + CORS) — поэтому диалог
//  опрашивает сервер через google.script.run.
// ═══════════════════════════════════════════════════════════════

// Секрет и адрес сервера — из Script Properties (⚙ Настройки проекта →
// Свойства скрипта). Ключи: SERVER_SECRET (обязателен), SERVER_BASE_URL.
// Секрет в коде не хранится — без Property запросы получат 403.
var _SP = PropertiesService.getScriptProperties();
var _BASE = _SP.getProperty('SERVER_BASE_URL') || 'https://ka.performance360.su';

var PARSER_CFG = {
  SERVER_SECRET : _SP.getProperty('SERVER_SECRET') || '',
  SERVER_RUN    : _BASE + '/run?cmd=',
  SERVER_STATUS : _BASE + '/status',

  PARAMS: [
    'Застройщик',
    'Рассрочка',
    'Ипотека',
    'Наличие лотов в продаже',
    'Этажность, корпуса, очередь',
    'Цены, за лот, за кв. метр',
    'Срок сдачи',
    'Инфраструктура, закрытая территория',
    'Видовые характеристики, паркинг и т.п.',
    'Метро, удалённость',
    'Статус дома — клубный, закрытая территория',
    'Текущие скидки/акции',
    'УТП в объявлениях',
    'Комментарии',
    'Источник ЦИАН',
    'Источник сайт',
    'Дата обновления',
  ],

  HIDDEN_PARAMS: ['Источник ЦИАН', 'Источник сайт', 'Дата обновления'],

  SOURCE_SHEET : 'Списки_конкурентов',
  LIB_SHEET    : 'Библиотека_данных',
  DIR_SHEET    : 'Справочник_проектов',
  DATA_COL     : 2,
  DEV_ROW      : 1,
  BRAND_ROW    : 2,
  COMP_START   : 3,

  COLOR: {
    DEV_BG   : '#1F4E79', DEV_FG   : '#FFFFFF',
    HDR_MAIN : '#C6EFCE', HDR_COMP : '#FFF2CC',
    PAR_ODD  : '#375623', PAR_EVEN : '#538135', PAR_FG: '#FFFFFF',
    DAT_MAIN : '#EAF4E8', DAT_ODD  : '#FFFFFF', DAT_EVEN: '#F5F5F5',
    FORMULA  : '#E8F5E9',
  },

  COL_A_W: 180, COL_DAT_W: 230,
  ROW_DEV_H: 30, ROW_HDR_H: 35, ROW_PAR_H: 80,

  TAB_COLORS: [
    '#1565C0','#AD1457','#6A1B9A','#2E7D32','#E65100',
    '#4E342E','#00695C','#37474F','#558B2F','#F9A825',
  ],
};

// ═══════════════════════════════════════════════════════════════
//  МЕНЮ
// ═══════════════════════════════════════════════════════════════
function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('🤖 ЦИАН Парсер')
    .addItem('▶ Запустить полный сбор',        'parserRunFull')
    .addItem('⏩ Докачать (пропустить OK)',      'parserRunResume')
    .addItem('🎯 Один проект...',               'parserRunOne')
    .addSeparator()
    .addItem('⏹ Остановить сбор',               'parserStop')
    .addItem('📊 Статус парсера',               'parserStatus')
    .addSeparator()
    .addItem('🔄 Создать вкладки матриц',       'parserBuildTabs')
    .addItem('🔗 Подтянуть формулы на вкладки', 'parserInjectFormulas')
    .addToUi();
}

// ═══════════════════════════════════════════════════════════════
//  КОМАНДЫ ЗАПУСКА  (UrlFetchApp — серверная сторона)
// ═══════════════════════════════════════════════════════════════
function parserRunFull()   { _parserRun('RUN_FULL'); }
function parserRunResume() { _parserRun('RUN_RESUME'); }

function parserStop() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  try {
    var resp = UrlFetchApp.fetch(PARSER_CFG.SERVER_RUN + 'STOP', {
      muteHttpExceptions: true,
      headers: { 'X-Auth-Secret': PARSER_CFG.SERVER_SECRET },
    });
    var data = JSON.parse(resp.getContentText());
    ss.toast(data.message || 'Сбор остановлен.', '⏹ Парсер', 6);
  } catch (e) {
    SpreadsheetApp.getUi().alert('❌ Не удалось подключиться к ВПС:\n\n' + e.message);
  }
}

// Серверная функция для кнопки «Стоп» в диалоге статуса
function parserStopFetch() {
  try {
    var resp = UrlFetchApp.fetch(PARSER_CFG.SERVER_RUN + 'STOP', {
      muteHttpExceptions: true,
      headers: { 'X-Auth-Secret': PARSER_CFG.SERVER_SECRET },
    });
    return JSON.parse(resp.getContentText());
  } catch (e) {
    return { error: e.message };
  }
}

function parserRunOne() {
  var ui = SpreadsheetApp.getUi();
  var resp = ui.prompt('Один проект', 'Введите название проекта (или часть):', ui.ButtonSet.OK_CANCEL);
  if (resp.getSelectedButton() !== ui.Button.OK) return;
  var name = resp.getResponseText().trim();
  if (!name) return;
  _parserRun('RUN_ONE', name);
}

function _parserRun(cmd, project) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var url = PARSER_CFG.SERVER_RUN + cmd + '&spreadsheet_id=' + ss.getId();
  if (project) url += '&project=' + encodeURIComponent(project);
  try {
    var resp = UrlFetchApp.fetch(url, {
      muteHttpExceptions: true,
      headers: { 'X-Auth-Secret': PARSER_CFG.SERVER_SECRET },
    });
    var data = JSON.parse(resp.getContentText());
    if (data.ok) {
      ss.toast(data.message || ('Команда «' + cmd + '» принята.'), '🤖 Парсер запущен', 6);
      parserStatus();
    } else {
      SpreadsheetApp.getUi().alert('⚠️ ' + (data.message || 'Парсер не запустился.'));
    }
  } catch (e) {
    SpreadsheetApp.getUi().alert('❌ Не удалось подключиться к ВПС:\n\n' + e.message);
  }
}

// ═══════════════════════════════════════════════════════════════
//  СТАТУС  (диалог опрашивает сервер через google.script.run)
// ═══════════════════════════════════════════════════════════════

// Серверная функция — вызывается из html-диалога. Делает запрос к
// ВПС через UrlFetchApp (без mixed-content/CORS) и отдаёт чистый
// объект статуса.
function parserStatusFetch() {
  try {
    var resp = UrlFetchApp.fetch(PARSER_CFG.SERVER_STATUS, {
      muteHttpExceptions: true,
      headers: { 'X-Auth-Secret': PARSER_CFG.SERVER_SECRET },
    });
    var code = resp.getResponseCode();
    if (code !== 200) return { error: 'HTTP ' + code };
    return JSON.parse(resp.getContentText());
  } catch (e) {
    return { error: e.message };
  }
}

function parserStatus() {
  var html = HtmlService.createHtmlOutput(_parserStatusHtml())
    .setWidth(520).setHeight(440).setTitle('Статус парсера');
  SpreadsheetApp.getUi().showModelessDialog(html, 'Статус парсера');
}

function _parserStatusHtml() {
  return [
'<!DOCTYPE html><html><head><base target="_top"><meta charset="utf-8"><style>',
'body{font-family:Arial,Helvetica,sans-serif;font-size:13px;margin:14px;color:#333}',
'h2{margin:0 0 12px;font-size:15px}',
'.badge{display:inline-block;padding:3px 11px;border-radius:12px;font-weight:bold;font-size:12px}',
'.b-run{background:#FFF3CD;color:#856404}.b-done{background:#D1ECF1;color:#0C5460}',
'.b-idle{background:#e9ecef;color:#495057}.b-err{background:#F8D7DA;color:#842029}',
'.row{display:flex;gap:8px;margin:6px 0;align-items:baseline}',
'.lbl{color:#666;min-width:110px;font-size:12px}.val{font-weight:500}',
'.bar{height:8px;background:#e9ecef;border-radius:5px;overflow:hidden;margin:10px 0 4px}',
'.bar>div{height:100%;background:#2E7D32;width:0;transition:width .4s}',
'.log{margin-top:12px;background:#1e1e1e;border-radius:6px;padding:10px;font-size:11px;',
'font-family:Consolas,monospace;line-height:1.55;max-height:170px;overflow-y:auto;color:#d4d4d4}',
'.log div{white-space:pre-wrap;word-break:break-word}',
'.btns{margin-top:14px;display:flex;gap:8px;align-items:center}',
'button{padding:6px 16px;border:none;border-radius:4px;cursor:pointer;font-size:13px}',
'.ok{background:#1F4E79;color:#fff}.ref{background:#e9ecef;color:#333}',
'.stop{background:#C62828;color:#fff;display:none}.stop.on{display:inline-block}',
'.tick{font-size:11px;color:#aaa;margin-left:auto}',
'.spinner{display:none;width:26px;height:26px;border-radius:50%;object-fit:cover;',
'animation:spin .9s linear infinite;vertical-align:middle;margin-left:8px;box-shadow:0 0 0 2px #f3d27a}',
'.spinner.on{display:inline-block}',
'@keyframes spin{to{transform:rotate(360deg)}}',
'</style></head><body>',
'<h2 id="ttl">📊 Статус парсера <img id="spin" class="spinner" src="data:image/jpeg;base64,/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAAQDAwQDAwQEAwQFBAQFBgoHBgYGBg0JCggKDw0QEA8NDw4RExgUERIXEg4PFRwVFxkZGxsbEBQdHx0aHxgaGxr/2wBDAQQFBQYFBgwHBwwaEQ8RGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhoaGhr/wAARCAC4ALgDASIAAhEBAxEB/8QAHQAAAAcBAQEAAAAAAAAAAAAAAAIEBQYHCAEDCf/EAD8QAAIBAwIEBAQEBAUDAwUAAAECAwAEEQUhBhIxQQcTUWEUInGBCJGhwRUjMlIWQoKx0WJykjNT8CSi0uHx/8QAGgEAAgMBAQAAAAAAAAAAAAAAAQQAAgMFBv/EAC0RAAICAQQBAwMEAQUAAAAAAAABAgMRBBIhMUEiMmETUXEFFEKxgSMzUpHw/9oADAMBAAIRAxEAPwCGhE7KPyoBBnGF+6iunB2xg+/SgOYZ3J9jXm2exwjnIP8A20P+kVwKgzmFfrijZ23GPcV0NndTmhyiYCARnPyAfaugRkdAPtR+YnPMM/ahhSP6agMIKEj36fkKMEXGRy/+IovIMH5j96Hl9wRU4JhBwq9OVT/pFcCDJ+VP/Gi8rDpk/Q0XLLnP6ioTB6FMD+hfyohRQctGv2UUA7AHcH6V0uWGD0/7qiyHb8BTGg3Crj/toBIznmRc+yijA5BGDj9q4RjIJz6H1qBwFMSgbIp/0igFUD+lT9VBowJHQ0YFTs3WjlgwjzCp/wC2v2FGCxn/ACqD7qK6UIz/AJv96LuNuvsRQ7JhHRGo35FI9QBXcKP8oH2FOWg8M6txPd/CcP6fcX1xsSIkLBfcnoo+pq/fDz8M8zst74hS+XGN1sLeTJP/AHuOg9h+dawqnY/SL23VUr1MobQOGdW4ou/heHtNm1CbuIosgD1Zug+5q7OE/wALWpXIin4s1KGwjZctbWyCSQexY/KPtmrZv/ELhHgONtH4as4prmIlfhrFFVFYf3N0+vU1CrrxK17ifUks4Lj+GRKfm+GyMMegLZyf0q056ajiT3P7I50r7rfYtqK18SPBHU+AY3v7crqejA7zogV4snADr+42+lCr/wCK5b+fwf1mTW7uMSiyk55PJDc6jIAwdsttv2zQo20xTTjwmsmmnslOL3eDEhX+oYz3IoDIG3zL6EUYb7Hr2NcIJJA2cdR60sdXIUEH+kj6H/mulR0Pyn32/XvXMAkn+kiugkfK4/PoaOC34ODmU9c+x2NAOvRxg13GR8hGP7W3Fc2Gxyp9GGR+dTvsAYAHdT9qGGGf/wCUUx8u5ym3UbinHRtA1fXZ/h9D0651GTIGLeIuB9SBgfeok28IDaSy2IObHXOfcV0P+XsavDhf8MfEmqCKbiK7ttHgYZaNf5swHuB8oP3q3NE8BuA+FrYSaxANTkXBaa/k2z7KML/vTMdNZJZfAjZraYcLn8GNoYnuXEdvE08jdERCxP0AqUaZ4XcX6wT8Bw1qRG3zPCYh+bYFbJtNX4N0CF/4Pb2kCx9Ra2oU7+4ApFe+KcCErYWLyAbc0rhR+QzVvpUw90/+hZ66x+yBmuw/Dnx5dqTJp9tadwJrpQf/ALc173P4bOO4YCyW9jcMDsiXYz9uYAfrWkZeO7wQCXyYIhygkHJ/eksXiHeTB2iS3IQZIZGA/PO1DdpfuzP91qfgyhe+EPHVgxWfhm/fGRzRIJAce6k1HLjhvWrSUxXOkX8Ui9Ve1cEfpW5bLj2SWBXurFFZtxyS529dxSscc2xZFNlckscEjlIHv1o7dO+pl1rbl3EwroXDGtcQ3nwWi6bdXtwGwyJGfkP/AFE7L960PwN+GO1hRLzj66NxLgH4K2cqi+zP1b7YHuau063ptosjWUAEkp8xwiBcsepJ7mq/4w1/U7iYldSW3RAHjtkTCsQejNnLeuOlHFFPL9TM56q67iPpRJZdd4Z4D002XD9pB/KUhbe0AAyP7m9fc5NU9xV4lcVcTGSzgkj0ywb+oW5IYr6Ficn6DFJzqNw80kkxVmZssAoUE/QdKYNWnFhbzXBISIZJOdwN9hSmo1VlkcLhfBSupRll8/kRF4tMHw9mPMuX6nqSfXFXJwdwnHZw6bZyqktxK5klmCcrMDvg532GetQ7wj4dYRXXEOsIVurpytukg/8ASjG2w9eufvVt6bpd9LqVpcWUZW3WQtNO74CqOqqO5O49Bvml9NTma4yXtnwQT8TfFK6TwvZcN2bckuoOHkVR0hQ7D7tj8jQqj/GfjD/GPHupXEDl7O1PwtsBuCqEgt92yfyoU/fL6ljZ0tLU6qUvL5ILKgU5B2PeuAhxg7EdD6VccX4ZuOXhAZ9LjOP6WuSce2y0ST8MnHEa5RtMlYf23RB/VRVVRbjoK1NP/JFPEcxKts46H1omcZVxn2q79O/C/wAXXj41O707T0H+bzGlJ+gUfvUosPwmklDqvExIH9SwWmD9mLftRjp7X4KvWUR/kZoIKnKnIp/4W4O1zjK7Frw9p0t2eYB3C4jiz3LHYCtT6V+HDgTSFB1U3WoyZyGubnkB77BcVPLbU9A4Zto9P0OCCGNRypFbqFQffv8ArW37eMObJYFrNemsVrLKs4H/AA0aRoypecZ3I1S4XBNshKwL9e7ffA9qtEa5oPDlv8Jo1vAix7eVaoERfrjb/eohrnE91e3bQSFlAbAQHCj3x3pptrTyS5L8xbfGMb1jLVxj6aV/kRkp2vNjySLVON9ZuXK6fHHZxdOYEMxHrvTFeTmWKZrmd5Gddy7E7+2aJc3SWaBpc77ADuaZtQuzdqAoKqN8eppGy2yT9TLRgl0hJLchRsrN7AUDaT3EUU8aNJE425N8EEgg/lQt7Se55jbKxdBkYpfpJuorkwQKEzlnifYA98emazyaYPKK4klMZlZ5YwRkEkginC7aOxfy4hywzQkf6hnenWXULfS4IIXgLxlWG2Mg+g9t8VFby889I0YYZXJXO/ynt9sfrRfCAuT0R5AULMwUY5d9sZqVCQKCVAJJpnlii8izVhlhCcD12yP1px06L4iKNIyAVXD56g96MFueGDwOkLym3LJ32GetMGq6L/FZ1nEvlSAYbIyCPXHrUqSMIigdFGBSeS1BLspOTuAK2lF44Amiq+KbdeF7eS8vZC9oozzquTnOMco704adwRacQQwtrIu7W5hlWZYmUAMmQRnrnJ+46VMNV4bttbsxb6hGsgDq6gqGwVOQd/fFOUMbWyM11KGZVAMjYGwz1rLa/wCRbczl6tqIHN5ItvG2F5y4QDfsfWk3iHxSfDbwrSJZzLqd1Eba2boSzAkv1PQEnPrinrhzTU12/murn4e60u0ZRCoBPNMNyxz8pABGMZ39xWZ/HnjccXcbTQWMnm6bpYNvBg/KWz/MYfVts+iiunUnTU5+X0Cqv69qj4XLKuKs+csdzuaFcJ/uP2FCleT0CNIXPj3xY0rGKKwgXOyeQWx9yaJF4+8WISZVsZBjobcj/Y1FOMeE73gbUVs9d/lxS5+HuwC0Ug9A3UH2O49xSJdIc8sMCpdTzRrLD5L83MuDnA9sEYPoaVnfq63iUmcSMKZRTwWDH46cS6jNFAgtbYtsWji+v92a9bnjniG+VhPq04B2IQhBj/TiqsSKaAszwMvK3KWKkBW9M+vtVsadwdI9lFeXEqyB0V1jRTnHfOapG/UTl7myShXHpCfT7TV9YuYJBJcuA2BPIzMFHcgk1JrDheKxSeXVZ/iG2KSZZSgGe+a9Z9TsOFNFDXc6W/UojuATk9lznH0qFanxvJrilNMV2jxjnccqn3C5yfvV5SafJRcvhDs93BZXYKu86Kd2IGT71IIJVmjWRDlWGQcVCdL06eeJpYueYxLmUnoPepVpkjNbIrgAqMEgYFaVcPBWSQouraO5j5ZRkdj6Uzm0wzRsuABgH1p+JGCKJ8p64NUuim8okXhDLa289reKUfywNixGxHpTkbbkvfjIieY7OvYjoaUPGSCvISp6/LRZJBDEzsCVVckgZrPGA5FE0EV5EySgFT36EfftUe1HSpLCYLJhlO6v60kTXw1yzPOrROuOQNgFT0+9OOp6hM1nFET58HMOVxufYH86qpRkngmGj2052uLlW5QVjjABPYAYp6tohbyxMueVjlj9aj+n3Igin6A4AB75yakdsEuUjRWIKqCQBW1b5AxxlnSJCWIG2wJxmuQyGSMMy8ud8VHuKuJ7HhyC0a8he+vLy4FtZWkHKZJ5SDhRzEAAdSxOBTDd6vx7p9pcatq8XDWk6VAplkgllmlljjAycyLhSwHoMfWnFXJ8+DNtR4LDAyTvQaKCYeVcqXgf5ZAO6nY/pWaLL8ZvCcesNZazp17BbBsC9gXnUe5QnmA+mT7VofQtc07iXSLXV9Du477T7pBJBPEchl/Y9iDuDRnXOKy0BSTfDPPxp4p1HgbgNDwnaIttcD4ZrhDj4VWGzKoG5O4yehIrF3OXyc7k9T1Nb2tLW04g0y80HWoRcWd1GylG6Y7/AEPcehrGniLwXNwDxVeaPLzSxKRJayEY8yJs8p+owQfcGt7m7IxsXX9D2hlGOa8c/wBkUVAAS3T1NCgAWJ5iCR69FoUng66aRrLh38RXCnEtkllxvZfATuuJfMh863Y9MjqQPqNvWl2o+D3AnHNvLe8FamNOuJFysmm3IaMH1MYPy/blrIGN8EY/elFjqF3pk4uNOuprOdejxSMh/MEU3+43LFkcnMloknmuWP6NHcQeCnFPC+iXL6Hrza5ZxjzprSePDsVGcjqGP5H3qt7PxF1a4tntIr6WHy8RkBypUeg3/Wru/DfxfrnFWj60nEV89+tpPGkMku7gMpJBPcbDH1NZy4jntLrxZ4v/AIaiR2wvJFjEahQOVuU4A981nbRXFKyHGfAgt0ZuuXOB4hhn17UzLqNzLdyYyTI3MSB2z6e1WRw1w/FckiV/ItIh879Cx7AflTV4ZaUTqct1dIrQLERynqSfb0qxmMVtby2dsi+Xz5VG3xnrikMRUso0zwLrKyg0CzIti0qSNnJwc7eo7UhQIgcIOUFicH3NEfUXSH4dSqwooAB649c0kv8AWbHQ9OudV1mQRWFpC007noFUE/cnoPrWnLwolfkaOPPEPh7wz0ZNU4xnYLO5W0tYhzSTsAScLnp6k7DIqiofxd3Os6r8Pp9pY6LYu3KkrxNcyRjsxXKgj1x+tUHxfxpqPjj4l2smu6nBpVnd3S2lm1y3LBYwM2BnHscse59B0Z/FDguz8O+Nb3QtI4hteI4rVUYX1oOVeZhkqcEjmHQ4JFdirSRjH1dicrXng3X/AIt4v057K31/UbOIaowfS9UgiV7S4JXIhcEAqxHTffsc1YfDOvxaq8lpfJFb61bopuYFzgg9GTO5U/odjVJ/hwmi8SfBy/4c19jcJbSmOBiTzwgqGRgeoKtkr9Kkc9zLa6fofEV60i6xpaEXRj6y8rGORT6hipP2FL2Vr7dDVTViwe3EFouncQXdoqFUJMsPpynrj6HNKbDU3fmRwp5SGCnp9frTp4kxAxaVrls6jkPIfVlbfH+9M2lC2nmRecjzSP5pGAAT6V5hxdeowvL/ALG17Uya2miMIkvluBOqr5nIEJJPXGx60XSNXtL3ieRYLtlItuQQMvLztzEnYjOQB2p1gl0/REis7dpPMlIwOUscnbmPYVCNRSbQNdS+lQvLbyGQlDy+YjZyPofSui8Raa8GUVubD28A1/xtkeeLMXDmm5jLJt5sxxkE+iqenrSH8TOvro3hw8M00lvbX13Fb3Msa8zJCWy7Be55Qdu9OGmca2kXiBNNPeh7HVtJ8yGMRsXtWtyzSK2AdmViw91IqG/iB1bQvETwwvk4a1myvpYeWfyklHOVU7jlPzAgEnGM7V2YPiL8CU+2mY38XdI4F0biaKDwr1264g0hrVJJ57lOUrMScqDgZGMHpsSRk4q5fwYcfXljxVe8H3EzSadqELXFvGzZEcyDJI9MrnIHUgVnG14Y1m9uGt9P0q9vZQM8tvbtIcevyg7VpP8ACb4QcRRcZni7W7O40iw0xXijS5hZJLiRlIICtghQDkn6Ad8OXOP03lmME9ywbo0piuoW7LsfMUH71WP4rdLt20vQNT5cXSzvblx1KFc4P0I/U1YunT89zGyZ+WRcH71CvxWBTwhopOOb+I4GfTy2z+1IVtPTywO1caiBk4At7DsKFGyANt/b1oUnh+D0IY4cZA29PSiqrEhApZmOFAGSfapp4c+GOt+Id/yaZH8Pp6Ni4vJVPlp7D+5sdh98VqnhPwn4Q8ObaK5lhjvNQTBN5dqGfm/6F6L9hn3reqiU+ekJXauFL29safw9aBdcLeH91NrFtLaTT3Uk5jkQqwRVUA4PqFJH1rKXl+Vx9qM0QLR3U0smMbqWbmxWwONONri40m6ttJgMccyFHmYjIU7EBffPWsxXukSaVrUl/wCcSzMSiAYCj96vfODSri+jkx3Sm5y8l7cO2OnxwWkukzvJBMvKykbqcDI6DpT/AD2caAthSeuSBvUB8N9auJYhHfMjDPLCCvKQPQeuTmpprYm+AnbzPL5V2J+vTPvXPaik8I1xyV7xlxTHpMpiKPMXdigXZcA770i8QrC44p8IdctdNGbq60tmjQZYlgA3KMdzy4qH+IGtvFqNppj2zFOUSiUb5JyMAY7d9+9STgbi6xtLSPTr5jbyIQEkJyHyxOPbG1CrxNBkuMHzze3liJEsToRsQykUILaSdxHBGzsdgAtfTJ/Dzw+1+5W7u9BtGmifmLm3VOY9ckLs2ffNPtrofCGhStcaVw9ptvKBvLFZohH0OM12VrYuOUhL6LKR/B1YXWlcPa7PcW8nIzIIiF2lZVJKgn6gferNsNI1m30C2m4igjiuWZ2mRWBCs7s+Me3Nj7VLoNfSQutlbxwKNyAuAffAxUa4pu726gd7afzGyAEAJ5AepAFczU6jfBuPkaqg49EU4j1Rpo106FjICfmHNnG/QDtS3R5fKhjiTCyw4IPdjnY01fwxrWYTXKMrsmFBO4PqfejQOxvYooWBmZgEGd81zorbHdjke2r2oufTFIWI3Zb4uaMO/mHJHqB6fSmvivSU1SCUJkTrGQmD/V3waS8P22HE1xcSXFwq8qsXPTO+PypXdxvNOeVmM/NhSO57CukqHJGGxqXZUenfHWF80VvdNahiSjlN29Vz67U9LrGsLewm4uYJYOYc+LWMEr37dafeJ+Gpr22ee2iKToQZIwOVgw/zD6/vUcskaVEkc5BAy2P2pPZKp7ZMkuXkmdlBdaurrYXDRIACzRMI8fXAHpUh0/S7zzFfV7tp1jiVECsVw3cnB+YnbrR9EvtLS2t7axkVWKYHMpUse/UbnNO0iZ37Ejr9aYguOXkWfYt0e2T4+CONcKzgkfTeql/Fdqqs3DulBgSPNuWGenRR+9XVw1CJL95MZEad/U1kvx71ttY8TdWAlDw2QS1jx0HKMsP/ACLU/H0ad48s00sd2oXwVoCEcMBsaFcwCpHTPT2oUpjJ3cJn0AmutJ4K02PTdAtIYAgxHBEuFX3OO/6mq91riOKOYSatdqJZclA74zjfb0FGmlJRtzzHuTVV8eJAuqo0UjPK0YEgJLBT7H9qbna7eOkebjBR/I8X/HlvqRW1giaGNju7sPmPYew96g+pzRXEzyEFiduu1JaJKTj2rFwWcl0/A78L68NNv4PiVZ4lcEcp3U57+1Wlc602sxtb29xG8bkYAYb43x1qiwyhwCNiQDirftOCbG5jtbrQtRMSwxnzSSGMjEdMZ+Xrg0tZDvBoiOa7aya3aT2Vva273Y5hA8rYCNn+oN223qGf4cvkaWB2jkmi5QxRvlbPUg+1WHc6Yun8vnXcLs2/JEeYge/oaYNYvRAkLRckcqk7c2eZe43rmU22puHk2aQ+6Ddz2ljBBcyAzphTgnBx0z/tTxNcSzjErDlB2A6VCdO1SO5JXmCTnoC3X6U+DUXihWOI8zYwWcdN6jlbD3gwn0OyOIskkhcdQa9EuA0qQwI0kzkBUAwSfTem/RYJL+5X4mUGNTlgd8ipo+m2tlMkmnM0swXmdxlsD1zTFUJSXKwRWbOCJcQ6ddW8Mcl9CIXz8oDBvl75++KiemwSHiK0UsY1mmAD98Hb96u25tf4jbET2SvKEwrSMP8A52qudR0OfTrrzYVy8LZwwBKkd63deMfBaFy3cka8RfEm54B8R+H7RlI4fktiZY4+XnkYMVYAnuBjH3q1dY1SyubLTeIOHnWS2mVXDKxwyt2I7HtUA454F0Lxm4ajZpk07X9NRlt7gscEkglSB1zj60itFk4a8MLHQbu5W6vVlaN2UHAUMW22HsPzrpbko8dMaUdzWCW6t4kwPxhw/wANaZbm7u9RXzJpVk/9NACSCNzkAe2xpTBDHeaozsFjikfDIOgI2/M4pi4S0XT9Jlg4sFuZNU+Ceyt5QThSxBJx69Rn0FS/h3TJvKaK8iSLnJOSvMzHrk0pc9yX3FrUovCHiGwjluYXUKphUhRjbGR0pzkdRPCgb5mPT2G9Jrm+s9IiiN5KsXOwjUkbs3ptQ0uKS7ma7k5i0x5YEI3Vc7fc1VR2rb5FJEz4eLRWl7MihmA+UE4yQCcVgXV7ybUdX1G7uzme4uJJJD1HMWJOPbJrd3Ft/BwfwFrF7NKI2hs5CGzgmRgQoHvzEAVgPLMPmbOTnJ9f/wB0/enCuEGNfp6y5SB743PUe9Cgdxn7H/mhSR18pGjLvjO2srBXLC4uGOFjB7e57VXt9fS6jcvPNgMxJAHYUmx1NdxTCR5ts5XhO+FbHbsa96T3KEj96sDrka4r1LqJZIWBB2OOoPcfapTwnqUfnCwubgWkcrkq5YheY42PpVfQTNpV81pdIFt52ZoZQduYn+k09AAjBFLWxjZHEjZPBYfFsTcOeR8PcwzyMfnRgckdQQP7eu9QW4vTdsTKWDHuTkCk1zdzzOrXEjzFECIXYkqo6AZ7Ckrys+RsB7VnCmFa9KLOTfY4wXghkyx+XckDv6VILXW1jiHm7KqbknoKhauVOc5+tHubmSW3aOIBSy4P0qTrjNepETx0TzhzjOM3pkt1BETDmV+jDNWZa8YQahJJIFS15l5FXORy1mnTb11uI4iAjLtkbcwxtn3qTxaxPGgXJJHQiolhcAaL1h4xnDFU8p0XZSVIyBtnrXhrGt2t7aE/M1zuHflAXl9MVTEHEV7FnDlgegNe8vEt2yPGpQK6YI7j3HpVvV0WrrdktqE9/r97aXa22kT+RFHIxRx8ucnv61cnBOkQcS6Zdx6jGP5gXyiVyA4GebceprP9mkt7qcCIrNI0igAdRvUh8VPGluD9CfhfhWV1128Qi5njx/8ATqxxgf8AUR0x0rWpRUlno6tkcRUY9lx2HFPCNsZ+DNR4i0460SxFujFvKcdBzAY5tv6c5r04L42sdZhuraSAwavp7tFNAnM2QpIDAnqCB33G9Zc8IOHL++vYtPvY3t7h5zcPO6cxCYBLFu5z2znJrV3CXBsekavq+rHGb6cSRgHcALgk/U5P+qr2tNLC6ENRFQxyPSWVvrbwXt3G4ERIjjdtgdwWx6np9qneg6VyAXdyAqgZjUjGPc0l0TSfjGE04xAp2H9x/wCKqbx+8YTpKS8KcNzD4t15b6eNt4lI/oBHRiOvoDW1Faivqz/wc/ErZ7IkK/EB4ojijUjw/olwW0mzf+eyHaeYE7+6r29T9qo0DkJB6H0716DD5Od/euEcwKt17Gl7LHbLdI9BTVGmCgjg7539fcUKKp5Tyt1HTNCqYNcFimNhnmHSi777VK4NLZYPMkQMzdAeoFJtU0BreATxEEn+pR0+1FWxzg89tI7QIyCMZFHkgliAMqMoPTIxkUUnf7VtkqN+o6dDe27RTpzIR26g+o9DUe0rUXLy2N6HS6hOFL9XUdD9amAGciorxbZfJFPHExZc/Ohwy/f9qpJeQrjg95X5gdsV5Ui029+JtAWZWddmI7+9K1fIJNDBcNQoyLzZ2rhUg4IoEPF7RZVYgAEdO29JPh7+BcQsXGdgpzj86cQcAjseuKHMc/TpVXFMsngapri/jhxOrKqnZycEf81JPD1ItQ1OK3uWWRpZMESHOxGxP3pvcLKrLModT1Brw0rOja9Y3QkaJFmyCBnC9wfzqmNr5GKbNsuB68TOH+JPDoXWo2mmPd28EzAXULZSHIyGIHzY3AzjGx3qkOEprrU+J2vbgx3VyxaWWW4Y5GTuw9W9PStb8b+IWo8I8T6Trksa6jwlrFottqKcnOkco2DHPTKkAjocUgi8CuEtQ1U8WcEag1rpNzEy3FhCwZFcnZkYnKqD/l39sU6oR52jisf8h78LOGooArzxTRX1woZnljwrRA5/lsMqwO2SDkdxtV26daPfXiQRL/LXeRv7V/5NQPgiyXhq2m0z4qafTWfzLdJW5jAx6hWP+UnfHbJq0ra/h0LhO91VwJPhoJZ3JXlLBASB37CrQpVkk88eTmapyyQ3xn8S7fw94f8A4dpDqNbvIylsi9YU6GQ/t6n6VjGeSWeR5p5GlkdizM5yWYncknqTTtxTxPe8X67d6xq8nPdXLZwOiL2UD0AwKaQepHasbrXOXHSOjpqFRH5fZ5AkbjevQEOOuD60Cgbfoa8sMp32/esex09GHMN9iKFcVg2x2PahQyDLNOR2BuUYgcsajc4/QURoo7dDGcFF65HWpTFAsMYSNcKB+dR+/tmSaRZfmVjkH1rCcNqOCmQjX5Y71zyryqowp7996ixBBIPbarCngtZA6qhHl9dtqh2rwJFc80ShUYZAHrW9UljaUlEbh1pPfWvxds8XNysw2Poa967nbNMFGQG5shZBkaAwTg7SptzD37Gu29yzYD9R1xU4ngjnXllUMvuKa7jh+3bLW+YmONhuPyqYCnxyN1s+31pRkHJ6g14vpd1AQIyGAYflSa9uZ9PA54DJnfZsHAyKq0FNitkAGR1olF02+gvYy6HllXZom2K++PT3pRKcgkAYHYVQJ5BSxwoyaJco9zBiMBZoyChPTNe0XyMWYgKOpJr0ieGXneGVHAbBwc4I96DLJ4eR50DxGn0/Sn0DivTF1vTZsqYJRghT2B6Ef7ete+h3cnBmofEcIarHPp87Zm0i/JU4z0V/6ebHQkjpvmmRwoAYqM9FPLn8quzwU8NbTVNTl1HiELL8MitFalduZs7k+2OnvVobpyUUb/X2LLQ/8J6np/F+JNLSZ5I2UT24Qkxnryk4x98496lPi1f/AOHvCfXTeusc11H5ESr2ZyAF98DO9KOPPFDQvCyKO3k0y4lnkXMUVtCEQ/Vug6e5rLXiJ4s6z4iTRpqJS10+Fy0NpHkKDvgk9zjv9aecoUQazlmdcbNTKLxiKZXoJOcHNGEnL1r1Kq4Py0VoRg8pI+tc7KO7lMAcUbYgg715GNhvjP0riuw2PWhhPomM9HoUPVTn2oVxZAdjtQo8omDZFIdQiSePBBLL/SR2pU5YjA/OvEjYgihLng84nyQyWyws3zkFmy21RHXlAMZQMQCQSfWrE1RY05jsSRuBUE1QBuZcYXPTrWdeVIvLDRG66DsaM6BScDFFXvTngyZwbg0Aa6O9A9agEc5cmvK4tYbpClxGsi+hHSvYfpQPWoTyMJ4ZiSUy20rKcEAEZI+ho/8ADp1iwSryDoT0NPQ2oDeiHkjMHDC3UssmqtJIpwETnIA99jTppXBWlS3kIaBzAjhpE8xsOB/lO/SnLG+O9Pmh2IlZjNExXGQ4JHf19azlhIsm8k5ks9LbTYDY28ECqFVIkQDGOgx9hUz4VkbQpbV84PNmbHcHqP8A56VENAshNchyuIoN8nu3apYO571jX3vBP7BvxD8JtxHwUNTsVEk2nHzTjqYj1I+mx+maxtkHv+ZzX0D4VkTVtBubG65ZVXmhdTvlWHQ/Y1gfWLE6dq2oWbE5triSIgj+1iP2p7U4kozXkd/Tpe6D8CQDOemfpQAI6E++9E5Rv/8AjRgpwev5Gkjrhwx9c4oZBByM5rzAb3/WjfNjrU4IdKKexWhXAWGcnehU5Jk2PgGk1wDg4yPpQoVeUVjJ5r5I/qKbN6VC9TGCwzQoVhH3YNCNzbORXmNqFCnUuCp31oGhQqpRAXvXKFCrJZZE8sOUICkb5xXsEQAlxtg9PWhQoMuellaGeUKM57VM7KBYIFjiyT1PuTQoUvb2kFPBOdMs/grRIyMOd3+ppYO5oUK1UUkZZyyZeHUciw6o8q8qvcAqfUBQKw/xpOJuL9flibMb6hOVPt5jUKFNWr/Rgv8A3kd0H+7MYg5P+bP0roDnOzGhQpXakdlvB3kc9j9zXRGTkcwz7b0KFZ9sruyDkUbFjmhQoUcE3M//2Q=="></h2>',
'<div class="row"><span class="lbl">Статус</span><span id="badge" class="badge b-idle">загрузка…</span></div>',
'<div class="row"><span class="lbl">Команда</span><span id="cmd" class="val">—</span></div>',
'<div class="row"><span class="lbl">Прогресс</span><span id="prg" class="val">—</span></div>',
'<div class="bar"><div id="barfill"></div></div>',
'<div class="row"><span class="lbl">Обновлено</span><span id="upd" class="val">—</span></div>',
'<div class="log" id="log"><div style="color:#888">загрузка…</div></div>',
'<div class="btns">',
'<button class="ok" onclick="google.script.host.close()">Закрыть</button>',
'<button class="ref" onclick="load()">↻ Обновить</button>',
'<button class="stop" id="stopbtn" onclick="stopRun()">⏹ Стоп</button>',
'<span class="tick" id="tick"></span>',
'</div>',
'<script>',
'function esc(s){return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");}',
'function render(d){',
'  if(!d||d.error){',
'    var b=document.getElementById("badge");b.textContent="❌ нет связи";b.className="badge b-err";',
'    document.getElementById("spin").className="spinner";',
'    document.getElementById("log").innerHTML="<div style=\\"color:#f88\\">"+esc(d&&d.error?d.error:"сервер недоступен")+"</div>";',
'    return;',
'  }',
'  var running=d.status==="РАБОТАЕТ";',
'  document.getElementById("stopbtn").className="stop"+(running?" on":"");',
'  var done=(d.status||"").indexOf("ГОТОВО")!==-1;',
'  document.getElementById("spin").className="spinner"+(running?" on":"");',
'  document.querySelector("#ttl").firstChild.textContent=running?"⏳ Парсер работает ":(done?"✅ Статус парсера ":"💤 Статус парсера ");',
'  var b=document.getElementById("badge");b.textContent=d.status||"—";',
'  b.className="badge "+(running?"b-run":done?"b-done":"b-idle");',
'  document.getElementById("cmd").textContent=d.command||"—";',
'  document.getElementById("prg").textContent=(d.progress||"—")+(d.eta?"   "+d.eta:"");',
'  document.getElementById("upd").textContent=d.updated||"—";',
'  var pct=0,m=(d.progress||"").match(/(\\d+)\\s*\\/\\s*(\\d+)/);',
'  if(m&&+m[2]>0)pct=Math.round(+m[1]/+m[2]*100);if(done)pct=100;',
'  document.getElementById("barfill").style.width=pct+"%";',
'  var lines=(d.log||[]).slice(-12);',
'  var el=document.getElementById("log");',
'  el.innerHTML=lines.length?lines.map(function(l){return "<div>"+esc(l)+"</div>";}).join(""):"<div style=\\"color:#888\\">лог пуст</div>";',
'  el.scrollTop=el.scrollHeight;',
'}',
'function load(){',
'  document.getElementById("tick").textContent="обновляю…";',
'  google.script.run.withSuccessHandler(function(d){render(d);countdown=10;})',
'    .withFailureHandler(function(e){render({error:e&&e.message?e.message:"ошибка"});})',
'    .parserStatusFetch();',
'}',
'function stopRun(){',
'  if(!confirm("Остановить текущий сбор?"))return;',
'  var b=document.getElementById("stopbtn");b.disabled=true;b.textContent="останавливаю…";',
'  google.script.run.withSuccessHandler(function(d){',
'    b.disabled=false;b.textContent="⏹ Стоп";load();',
'  }).withFailureHandler(function(e){',
'    b.disabled=false;b.textContent="⏹ Стоп";alert("Ошибка: "+(e&&e.message?e.message:"?"));',
'  }).parserStopFetch();',
'}',
'var countdown=10;',
'function tick(){countdown--;document.getElementById("tick").textContent="обновление через "+countdown+" с";if(countdown<=0){countdown=10;load();}}',
'load();setInterval(tick,1000);',
'</script></body></html>'
  ].join('\n');
}

// ═══════════════════════════════════════════════════════════════
//  СОЗДАТЬ ВКЛАДКИ МАТРИЦ
// ═══════════════════════════════════════════════════════════════
function parserBuildTabs() {
  var ss  = SpreadsheetApp.getActiveSpreadsheet();
  var src = ss.getSheetByName(PARSER_CFG.SOURCE_SHEET);
  if (!src) { SpreadsheetApp.getUi().alert('Вкладка "' + PARSER_CFG.SOURCE_SHEET + '" не найдена.'); return; }

  var data    = src.getDataRange().getValues();
  var numCols = src.getLastColumn();
  var devRow  = data[PARSER_CFG.DEV_ROW   - 1];
  var bRow    = data[PARSER_CFG.BRAND_ROW - 1];

  var devOrder = [], devColorMap = {};
  for (var c = PARSER_CFG.DATA_COL - 1; c < numCols; c++) {
    var d = _pStr(devRow[c]);
    if (d && !devColorMap[d]) {
      devColorMap[d] = PARSER_CFG.TAB_COLORS[devOrder.length % PARSER_CFG.TAB_COLORS.length];
      devOrder.push(d);
    }
  }

  var created = 0, skipped = 0;
  for (var c = PARSER_CFG.DATA_COL - 1; c < numCols; c++) {
    var dev   = _pStr(devRow[c]);
    var brand = _pStr(bRow[c]);
    if (!brand) continue;

    var tabName  = _pTabName(dev, brand);
    var tabColor = devColorMap[dev] || PARSER_CFG.TAB_COLORS[0];

    // Только новые: существующую вкладку НЕ трогаем — сохраняем её данные,
    // формулы и форматы. Чтобы пересоздать конкретную матрицу — удали её
    // вручную и запусти снова, создастся как новая.
    if (ss.getSheetByName(tabName)) { skipped++; continue; }

    var comps = [];
    for (var r = PARSER_CFG.COMP_START - 1; r < data.length; r++) {
      var v = _pStr(data[r][c]);
      if (v) comps.push(v);
    }

    var sheet = ss.insertSheet(tabName);
    _pBuildTable(sheet, dev, brand, comps, tabColor);
    created++;
  }

  SpreadsheetApp.getUi().alert('Создано новых вкладок: ' + created +
    ' · пропущено существующих: ' + skipped +
    '\n\nДальше → «Подтянуть формулы на вкладки»');
}

// ═══════════════════════════════════════════════════════════════
//  ПОДТЯНУТЬ ФОРМУЛЫ
// ═══════════════════════════════════════════════════════════════
function parserInjectFormulas() {
  var ss  = SpreadsheetApp.getActiveSpreadsheet();
  var src = ss.getSheetByName(PARSER_CFG.SOURCE_SHEET);
  var lib = ss.getSheetByName(PARSER_CFG.LIB_SHEET);
  if (!src) { SpreadsheetApp.getUi().alert('Нет ' + PARSER_CFG.SOURCE_SHEET + '.'); return; }
  if (!lib) { SpreadsheetApp.getUi().alert('Нет ' + PARSER_CFG.LIB_SHEET + '.'); return; }

  var data    = src.getDataRange().getValues();
  var numCols = src.getLastColumn();
  var devRow  = data[PARSER_CFG.DEV_ROW   - 1];
  var bRow    = data[PARSER_CFG.BRAND_ROW - 1];

  var displayParams = PARSER_CFG.PARAMS.filter(function(p) {
    return PARSER_CFG.HIDDEN_PARAMS.indexOf(p) === -1;
  });

  // Библиотека: col1=Проект, col2=ЦИАН URL, col3=Сайт URL, col4+=PARAMS
  function libCol(paramName) {
    return PARSER_CFG.PARAMS.indexOf(paramName) + 4;
  }

  var injected = 0, skipped = 0;
  for (var c = PARSER_CFG.DATA_COL - 1; c < numCols; c++) {
    var dev   = _pStr(devRow[c]);
    var brand = _pStr(bRow[c]);
    if (!brand) continue;

    var comps = [];
    for (var r = PARSER_CFG.COMP_START - 1; r < data.length; r++) {
      var v = _pStr(data[r][c]);
      if (v) comps.push(v);
    }

    var tabName = _pTabName(dev, brand);
    var sheet   = ss.getSheetByName(tabName);
    if (!sheet) continue;

    // Уже заполненную формулами вкладку не трогаем — тянем только на новые.
    // Признак «уже заполнена» — формула в первой ячейке данных бренда (R3C2).
    if (sheet.getRange(3, 2).getFormula()) { skipped++; continue; }

    var allProjects = [brand].concat(comps);
    for (var pi = 0; pi < allProjects.length; pi++) {
      var projName = allProjects[pi];
      var col      = pi + 2;

      if (pi > 0) {
        sheet.getRange(1, col)
          .setFormula(_pVlookup(projName, libCol('Застройщик')))
          .setBackground(PARSER_CFG.COLOR.FORMULA);
      }

      for (var i = 0; i < displayParams.length; i++) {
        sheet.getRange(i + 3, col)
          .setFormula(_pVlookup(projName, libCol(displayParams[i])))
          .setBackground(PARSER_CFG.COLOR.FORMULA);
      }
    }
    injected++;
  }

  SpreadsheetApp.getUi().alert('Формулы подтянуты на новые вкладки: ' + injected +
    ' · пропущено уже заполненных: ' + skipped + '.');
}

// ═══════════════════════════════════════════════════════════════
//  ПОСТРОЕНИЕ ПУСТОЙ ТАБЛИЦЫ
// ═══════════════════════════════════════════════════════════════
function _pBuildTable(sheet, developer, ownBrand, competitors, tabColor) {
  var allProjects   = [ownBrand].concat(competitors);
  var n             = allProjects.length;
  var totalCols     = 1 + n;
  var displayParams = PARSER_CFG.PARAMS.filter(function(p) {
    return PARSER_CFG.HIDDEN_PARAMS.indexOf(p) === -1;
  });
  var totalRows = displayParams.length + 2;

  var curCols = sheet.getMaxColumns();
  if (totalCols > curCols) sheet.insertColumnsAfter(curCols, totalCols - curCols);
  var curRows = sheet.getMaxRows();
  if (totalRows > curRows) sheet.insertRowsAfter(curRows, totalRows - curRows);

  sheet.setColumnWidth(1, PARSER_CFG.COL_A_W);
  for (var c = 2; c <= totalCols; c++) sheet.setColumnWidth(c, PARSER_CFG.COL_DAT_W);

  // Строка 1: застройщик
  sheet.setRowHeight(1, PARSER_CFG.ROW_DEV_H);
  sheet.getRange(1,1,1,totalCols)
    .setBackground(PARSER_CFG.COLOR.DEV_BG).setFontColor(PARSER_CFG.COLOR.DEV_FG)
    .setFontFamily('Arial').setFontSize(9).setFontWeight('bold')
    .setBorder(true,true,true,true,true,true,'#BFBFBF',SpreadsheetApp.BorderStyle.SOLID);
  sheet.getRange(1,1).setValue('Застройщик').setHorizontalAlignment('left');
  sheet.getRange(1,2).setValue(developer);

  // Строка 2: заголовки проектов
  sheet.setRowHeight(2, PARSER_CFG.ROW_HDR_H);
  sheet.getRange(2,1)
    .setBackground(PARSER_CFG.COLOR.HDR_MAIN).setFontWeight('bold').setFontFamily('Arial').setFontSize(9)
    .setBorder(true,true,true,true,true,true,'#BFBFBF',SpreadsheetApp.BorderStyle.SOLID);
  for (var p = 0; p < n; p++) {
    sheet.getRange(2, p+2)
      .setValue(allProjects[p])
      .setBackground(p === 0 ? PARSER_CFG.COLOR.HDR_MAIN : PARSER_CFG.COLOR.HDR_COMP)
      .setFontFamily('Arial').setFontSize(9).setFontWeight('bold')
      .setHorizontalAlignment('center').setVerticalAlignment('middle').setWrap(true)
      .setBorder(true,true,true,true,true,true,'#BFBFBF',SpreadsheetApp.BorderStyle.SOLID);
  }

  // Строки 3+: параметры
  for (var i = 0; i < displayParams.length; i++) {
    var row = i + 3;
    var odd = (row % 2 === 1);
    sheet.setRowHeight(row, PARSER_CFG.ROW_PAR_H);
    sheet.getRange(row,1)
      .setValue(displayParams[i])
      .setBackground(odd ? PARSER_CFG.COLOR.PAR_ODD : PARSER_CFG.COLOR.PAR_EVEN)
      .setFontColor(PARSER_CFG.COLOR.PAR_FG)
      .setFontFamily('Arial').setFontSize(8).setFontWeight('bold')
      .setHorizontalAlignment('left').setVerticalAlignment('middle').setWrap(true)
      .setBorder(true,true,true,true,true,true,'#BFBFBF',SpreadsheetApp.BorderStyle.SOLID);
    for (var pp = 0; pp < n; pp++) {
      var bg = (pp === 0) ? PARSER_CFG.COLOR.DAT_MAIN : (odd ? PARSER_CFG.COLOR.DAT_ODD : PARSER_CFG.COLOR.DAT_EVEN);
      sheet.getRange(row, pp+2)
        .setBackground(bg).setFontFamily('Arial').setFontSize(8)
        .setHorizontalAlignment('left').setVerticalAlignment('top').setWrap(true)
        .setBorder(true,true,true,true,true,true,'#BFBFBF',SpreadsheetApp.BorderStyle.SOLID);
    }
  }

  sheet.setFrozenRows(2);
  sheet.setFrozenColumns(1);
  sheet.setTabColor(tabColor || '#538135');
}

// ═══════════════════════════════════════════════════════════════
//  ВСПОМОГАТЕЛЬНЫЕ
// ═══════════════════════════════════════════════════════════════
function _pVlookup(projectName, libColNum) {
  var key   = '"' + projectName.replace(/"/g, '""') + '"';
  var range = "'" + PARSER_CFG.LIB_SHEET.replace(/'/g,"''") + "'!$A:$ZZ";
  return '=IFERROR(VLOOKUP(' + key + ';' + range + ';' + libColNum + ';0);"")';
}

function _pStr(v)           { return (v || '').toString().trim(); }
function _pTabName(dev, br) {
  return (dev + ' ' + br).trim().replace(/[\/\\?*\[\]:]/g,'-').substring(0,100);
}
