# OCR сканированных PDF-источников CP/M — отчёт

Дата: 2026-12-13. Задание 2 из `docs/CPM_ACCEPTANCE_TASKS.md`.

## Что распознавано

| Документ | Страниц | Движок | Извлечено символов | Файл текста |
|---|---|---|---|---|
| PL/M-80 Programming Manual (Intel, Jan 1980, №9800268B) | 125 | Windows.Media.Ocr (en-US) | ~210 200 | `docs/ocr/PLM80_Programming_Manual.txt` |
| CP/M Assembler (ASM) User's Guide (Digital Research, 1976/1978) | 30 | Windows.Media.Ocr (en-US) | ~33 700 | `docs/ocr/ASM.txt` |

Источники: `C:\xerj-data\micro-80-cpm-git\docs\` (клон prokushev/micro-80-cpm,
HEAD `58eef422`). Оба PDF — сканы без текстового слоя (подтверждено PyMuPDF:
0 страниц с текстом среди первых 10).

## Методика

1. Рендер страниц в PNG ~200 DPI (PyMuPDF 1.28.2, `Matrix(200/72)`).
2. OCR встроенным движком Windows.Media.Ocr (en-US) — пакетно, одним процессом
   PowerShell (WinRT `OcrEngine.RecognizeAsync`); tesseract в системе отсутствует.
3. Сборка постраничного текста с маркерами `--- Page N ---` в `docs/ocr/`.

## Качество

- PL/M-80: заголовки, номера заказов, копирайты, таблицы инструкций распознаются
  чисто; пример: «PL/M-80 PROGRAMMING MANUAL / Manual Order No: 9800268B /
  Copyright 0 1976, 1977, 1978 Intel Corporation».
- ASM: «CP/M ASSEMBLER (ASM) USER'S GUIDE / (c) 1976, 1978 COPYRIGHT DIGITAL
  RESEARCH»; отдельные опечатки OCR допустимы («RESERRCH» вместо «RESEARCH»).
- Текст пригоден для поиска по ключевым словам (имена инструкций, директивы,
  регистры); для цитирования сверять с оригиналом-сканом.

## Вне объёма (кандидаты на будущий OCR)

- `Computing_Power_Manual.pdf` (125 с.) — текстовый слой есть, но зашумлён
  (артефакты скана); при необходимости уточнить рендером + OCR.
- `121617-001_Utilities_Users_Guide...pdf` (70 с.) и `cpm22-m.pdf` (317 с.) —
  уже имеют чистый текстовый слой, OCR не требуется.
- `WaiteOSCPM1986.djvu` — формат DjVu, отдельная обработка.

## Связанные правки

- `docs/CPM_MATERIALS_ANALYSIS.md` §7: ограничение «нужен OCR» снято для двух PDF.
- Тексты лежат в `docs/ocr/` — под контралем git и индексом xerj (поиск по CP/M-терминам).