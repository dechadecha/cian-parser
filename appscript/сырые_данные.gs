/**
 * Шаг 0: создание вкладки «Сырые_данные».
 * Добавить в существующий Apps Script проект и запустить createRawDataSheet().
 * Структуру вкладок и VLOOKUP-формулы не трогает.
 */
function createRawDataSheet() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheet = ss.getSheetByName('Сырые_данные');

  if (sheet) {
    SpreadsheetApp.getUi().alert('Вкладка «Сырые_данные» уже существует — ничего не изменено.');
    return;
  }

  sheet = ss.insertSheet('Сырые_данные');

  const headers = [
    'Проект',            // A — ключ, совпадает со Справочник_проектов
    'ЦИАН URL',          // B
    'Сырой текст ЦИАН',  // C — полный видимый текст страницы ЖК
    'Сырой текст сайта', // D — текст сайта застройщика (может быть пустым для SPA)
    'Дата парсинга',     // E — ISO-метка времени
    'Статус'             // F — OK / ERROR / SKIP с пояснением
  ];

  sheet.getRange(1, 1, 1, headers.length).setValues([headers])
    .setFontWeight('bold')
    .setBackground('#1a73e8')
    .setFontColor('#ffffff');

  sheet.setColumnWidth(1, 180);  // Проект
  sheet.setColumnWidth(2, 250);  // ЦИАН URL
  sheet.setColumnWidth(3, 400);  // Сырой текст ЦИАН
  sheet.setColumnWidth(4, 400);  // Сырой текст сайта
  sheet.setColumnWidth(5, 140);  // Дата
  sheet.setColumnWidth(6, 200);  // Статус
  sheet.setFrozenRows(1);

  // Перенос текста выключаем, чтобы строки с сырым текстом не раздувались
  sheet.getRange('C:D').setWrapStrategy(SpreadsheetApp.WrapStrategy.CLIP);

  SpreadsheetApp.getUi().alert('Вкладка «Сырые_данные» создана.');
}
