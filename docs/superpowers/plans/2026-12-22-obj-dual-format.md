# План: OBJ dual-format — JSON (канонический) + классический ASCII

**Goal:** `assemble8080` хранит .obj в JSON (`i8080-obj-v1`, основной рабочий формат,
без изменений) и дополнительно умеет записывать/читать классический ASCII OBJ
в духе Intel HEX/OMF-80 для интероперабельности и ручного осмотра.

**Architecture:** in-memory модель `ObjectFile` не меняется (все 12 потребителей API
не затрагиваются). Меняется только слой сериализации в `objfile.py`:
`save_obj(path, obj, fmt='json'|'classic')`, `load_obj` с автоопределением
(первый непробельный символ `{` → JSON, иначе → классика).

**Спецификация классического формата (документируется в ASSEMBLER_GUIDE.md §7.2):**
- Строка: `:LLTTAAAA<data…><CC>` + CRLF, hex заглавными; LL = число байтов
  записи после LL (type+addr+data); CC = контрольная сумма:
  `(LL + сумма всех байтов записи) & 0xFF == 0`.
- Типы записей: `00` — данные (AAAA = абсолютный адрес первого байта),
  `01` — EOF (обязательна,AAAA=0000), `10` — определение символа
  (AAAA = абсолютный адрес, data = ASCII-имя), `11` — внешний символ
  (AAAA=0000, data = имя). Неизвестный тип → ValueError.
- Данные режутся на записи ≤16 байт; org выводится как min адрес записей 00;
  разрывы между сегментами заполняются 0x00.
- Осознанные потери при классическом экспорте (не выражаются в HEX-стиле):
  relocations, data_lines (аннотации MAP), case_sensitive, source, size
  (восстанавливается как len(data)); exports при чтении = все имена символов.

**Global Constraints:** обратная совместимость — существующие .obj (JSON) читаются
как раньше; golden-байты сборок не меняются; мнемоники/директивы не трогаем;
стиль тестов — standalone (check/print + ✅/❌, exit 1 при провале).

## Задачи

### 1. Тест (RED)
- [ ] `tests/test_obj_dual_format.py`: JSON-канон (round-trip всех полей),
      структура классики (':'-префикс, LL, checksum, конкатенация type-00 == data,
      EOF, символы/экстёрны), round-trip классики (org/data/symbols/imports,
      идемпотентность повторной записи), end-to-end линковка классических
      объектов (link + link_from_script с .lnk/COMFILE), ошибки (мусор →
      ValueError, неверная версия JSON → ValueError, неизвестный fmt → ValueError).
- [ ] Прогон: падает (save_obj не принимает fmt; классика не парсится).

### 2. Реализация (GREEN)
- [ ] `assemble8080/objfile.py`: `_classic_line` (сборка записи + checksum),
      ветка `fmt='classic'` в `save_obj`, `_load_obj_classic` (парсер сегментов/
      символов/экстёрнов/EOF с проверками), `_load_obj_json` (существующий код),
      автоопределение в `load_obj`. `ObjectFile`/`OBJ_FORMAT_VERSION` без изменений.
- [ ] Прогон теста: green.

### 3. Проверка и документация
- [ ] Полный шлюз `run_tests.py` (51 файл, 1467+ новых проверок, 0 провалов).
- [ ] 4 standalone-скрипта ассемблера — exit 0.
- [ ] ASSEMBLER_GUIDE.md §7.2: таблица форматов + спецификация классики.
- [ ] CHANGES.md (Unreleased 2026-12-22), PROJECT_SNAPSHOT.md (build_snapshot.py).

### 4. Финализация
- [ ] Удалить временные _*.py/_*.txt; коммит в master (git commit -F UTF-8).
- [ ] `xerj autoindex --prefix i8080ci` + field report.

## Review Focus
- Обратная совместимость: старые JSON-.obj (примеры 04_multifile) грузятся без изменений.
- Идемпотентность классической записи (save→load→save == исходный текст).
- Checksum/LL-арифметика совпадает между writer и parser и тестом.
- Линковка классических объектов даёт те же байты, что и JSON-путь.