# План: OMF-80 приём .obj + контрольный поверхностный тест CP/M (B1/B2/B6)

**Goal:** (1) `load_obj` принимает бинарный OMF-80-стиль (типизированные записи,
Intel OMF family — источник: Wikipedia «Object Module Format (Intel)», спецификации
OMF-51/OMF-86, унаследованные от OMF-80); (2) поверхностный контрольный тест
B1/B2/B6 из CPM_REVIEW_CHECKLIST.md (полная приёмка — на стороне CP/M-проекта).

**Архитектура:** `assemble8080/objfile.py` — третье значение `fmt` для `save_obj`
(`'omf80'`) + автоопределение в `load_obj` по первым байтам: `{` → JSON,
`:` → классический ASCII, иначе → OMF-80 lite (бинарный). Модель `ObjectFile`
не меняется.

**Спецификация OMF-80 lite (наша подмножество-спека, задокументирована):**
- Запись: `[type 1B][len 2B LE][data len байт][chk 1B]`;
  `chk = (-(type + len_lo + len_hi + sum(data))) & 0xFF`.
- Типы: `A0/A1` LEDATA (data = `[offset 2B LE][payload]`), `90/91` PUBDEF
  (data = `[offset 2B LE][ASCII-имя]`), `8C` EXTDEF (data = ASCII-имя),
  `8A/8B` MODEND (пустые данные, обязательный терминатор); `88` COMENT,
  `98/99` SEGDEF, `9A` GRPDEF, `9C/9D` FIXUPP, `B0` COMDEF, `C2/C3` COMDAT —
  при чтении пропускаются (терпимый приём неизвестных типов).
- org = минимальный LEDATA-offset; разрывы сегментов → 0x00; exports = sorted(symbols);
  relocations/data_lines/case_sensitive/source — пустые (FIXUPP не читается).
- Писатель: LEDATA чанками ≤240 Б; PUBDEF по символам (sorted); EXTDEF по imports; MODEND в конце.
- Ограничение (честно зафиксировать): точная байтовая сверка с реальными файлами
  Intel M80/L80 отложена до появления образца; парсер терпим, спецификация документируется.

**Global Constraints:** обратная совместимость — JSON и классический форматы грузятся
как раньше (существующие 34 проверки green); golden-байты сборок не меняются;
поверхностный тест не дублирует тяжёлую сессию test_cpm_acceptance (свои минимальные
хелперы, т.к. тот модуль без `__main__`-гарда); мнемоники/директивы не трогаем.

## Задачи

### 1. Тесты (RED)
- [ ] `tests/test_omf80_obj.py`: структура записей (chk/len/MODEND-терминатор),
      LEDATA-конкатенация == data, адреса от org, PUBDEF-символы, EXTDEF-импорты,
      round-trip + идемпотентность, терпимый пропуск неизвестного типа,
      end-to-end линковка (link trim + символы), ошибки (нет MODEND / битый chk /
      пустой файл → ValueError), неизвестный fmt → ValueError.
- [ ] `tests/test_cpm_surface.py`: B1 — каталог RAM-образа: 19 занятых слотов,
      слот 19+ = 0xE5; B2 — CH: EX@12=0, RC@15 ∈ 1..16, map[0]=1, FT='COM';
      PIP: EX=0, RC@15=58, map[0]=8; имена == FULL_SET; B6 — сессия: boot → CH →
      «CHANGER» на экране. Хелперы дублируются минимально (make_system/video_text/
      run_until/type_string/type_key + константы).
- [ ] Прогон: omf80 падает (fmt unknown), surface — по факту (контрольные проверки).

### 2. Реализация (GREEN)
- [ ] `objfile.py`: константы типов, `_omf80_rec` (сборка), `_omf80_encode`,
      `_load_obj_omf80` (парсер байтов), байтовое автоопределение в `load_obj`,
      ветка `fmt='omf80'` в `save_obj`.
- [ ] Прогон обоих тестов: green.

### 3. Проверка и документация
- [ ] Шлюз run_tests.py: 53 файла (51 + 2), 1501 + новые проверки, 0 провалов.
- [ ] ASSEMBLER_GUIDE.md §7.2: таблица OMF-80 lite + правило автоопределения.
- [ ] CPM_REVIEW_CHECKLIST.md: B1/B2/B6 → ✅ (поверхностно, tests/test_cpm_surface.py);
      полная приёмка — за CP/M-проектом.
- [ ] CHANGES.md (Unreleased 2026-12-22, вторая запись), PROJECT_SNAPSHOT.md.

### 4. Финализация
- [ ] Удалить временные файлы; коммит (git commit -F UTF-8); xerj autoindex + feedback.

## Review Focus
- Автоопределение не ломает JSON/классику (регресс 34 проверок dual-format).
-_chk/-len арифметика согласована между писателем, парсером и тестом.
- Терпимость к неизвестным типам записей без потери MODEND-термина.
- Поверхностный тест: ожидаемые RC/map согласованы с фактическим образом
  (проверить прогоном; при расхождении — investigate, не подгонка вслепую).