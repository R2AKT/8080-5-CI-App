# Статус проекта CP/M для Микро-80 / Intel 8080

**Дата:** 2026-12-18 · **Ветка master** (этот проект; схема 2026-12-18 — квазидиск 256 КиБ + отдельный RAM-образ) · источник c:\AI\CP_M (ветки main/cpm-future)

## Кратко

CP/M 2.2 реконструирована для Микро-80 / i8080-5 CI. Поставка полная: ядро (BIOS/BDOS/CCP/загрузчик/терминал) + все обязательные утилиты, sign-on восстановлен, MS-DOS-вставка убрана, образ квазидиска — РОВНО 256 КиБ (4 банка × 64 КиБ, все 19 программ конфигурации C1) + отдельный RAM-образ 64 КиБ (схема 2026-12-18), протестирован на эмуляторе 8080-ci. По итогам верификации 2026-12-13…15 исправлены два дефекта: **каталог образа в формате BDOS** (запуск внешних .COM) и **мусорное сообщение CCP при неизвестной команде** (патч staddr). Ветка `cpm-future` подготовлена под богатую платформу (прерывания/таймер/RTC/CF IDE/USART/UART/FPU) и содержит все исправления (слияние main).

## Переносимость путей и интеграция (2026-12-15)

Инструменты `tools/` переведены на переносимые пути (`tools/cpm_paths.py`): рабочий каталог
`--root PATH` > `CPM_ROOT` > каталог запуска; внешние входы (канонический клон upstream,
область стороннего анализа, xerj-данные, кросс-ассемблер) — через переменные окружения.
Интеграционные тесты: `integration_smoke_test.py` 12/12 (образ + профиль + платформа 8080-ci:
headless-boot → sign-on → DIR/FOOBAR/CH) и `integration_portability_test.py` 6/6 (три режима
root, валидация, статический скан, параметризация). Лицензии и происхождение материалов —
`LICENSE-SUPPLEMENT.md` (образы/исходники CP/M используются на правах исходных репозиториев).
Поставка обновлена бандлом `C:\xerj-data\backups\cp-m-2026-12-15-portability.bundle` (main +
cpm-future, verify okay); переиндексация xerj — лог `artifacts/coordinator/DEEP_AUDIT_20261215/xerj_index_portability.log`.

## Исправленные дефекты (верификация 2026-12-13…15)

### 1. Запуск внешних .COM — каталог в формате BDOS (коммит `83577c1`, `d5939e1`)
- **Симптом:** работали только встроенные команды CCP; внешние .COM не запускались.
- **Причина (наша сборка):** каталог образа был в «чужом» формате — rc в б14 вместо б15, карта в б15 вместо б16, блоки 0-основанные. BDOS (`src/bdos/bdos.asm`) читает: EX@б12, байтов посл.записи@б13, recnt@**б15**, карта блоков 1-основанная@**б16–31**. При RC=0 diskread сразу возвращал EOF — CCP грузил 0x100 с нулевой TPA.
- **Фикс:** `build_quasidisk.py` + `cpm_full_image_test.py`; пустые слоты каталога = 0xE5 (маркер конца DIR CCP).
- **Проверка:** `cpm_launch_test.py` **16/16 PASS** (BDOS open = функция 15; после open DMA переустановить функцией 26; recnt/map/данные байт-в-байт). Кросс-проверка сторонней анализ-областью: `docs/CPM_COM_LAUNCH_CROSSCHECK_20261214.md` (образ 468a91b1…, их тесты 24/24 + 8/8).

### 2. Мусор при неизвестной команде — staddr в CCP (коммит `b4e92c0`, `986d155`)
- **Симптом:** при вводе несуществующей команды — мусор и «рваное» сообщение, затем перезапуск CCP.
- **Причина (из GitHub-поставки):** в `fillfcb` вместо адреса первого непробельного символа в `staddr` сохранялся аккумулятор (`ld (staddr),a` вместо `ld (staddr),hl`); comerr печатал по адресу 0xFFxx (ROM монитора). Баг-байт `32 8A C4` (STA) в поставочном `bin/ccp.bin` и строка 492 `src/ccp/ccp.asm`.
- **Фикс:** однобайтовый патч входа сборки `ref_micro80/github/bin/ccp.bin` смещение 0x245 (адрес C645): `32 8A C4` → `22 8A C4` (**STA → SHLD C48Ah**); скрипт `tools/patch_ccp_staddr.py` (идемпотентный, с самопроверкой). Источник: `ccp.asm` строка 492 `ld (staddr),a` → `ld (staddr),hl` для пересборки.
- **Проверка:** `cpm_unknown_cmd_test.py` **9/9 PASS** («FOOBAR?» → промпт «A>», без WBOOT-падения); демо «до» на баг-копии воспроизводит симптом (6/9). Кросс-проверка: сторонний анализ (коммит 5dd2361) сошёлся один-в-один, `verify_third_party_unknown_cmd_fix.py` **14/14 PASS**, их тесты 24/24 + 8/8.

## Конвертация исходников в мнемоники Intel 8080 (2026-12-15)

- **Конвертированы** (на обеих ветках main + cpm-future) четыре файла `ref_micro80/github/src/`: `bios/bios.asm`, `comheader/comheader.asm`, `monterm/monterm.asm`, `vt52term/vt52term.asm` — мнемоники Intel 8080 строго по `OPCODE_REFERENCE.md`; комментарии сохранены и расширены. Добавлен отсутствовавший `inc/vt52term.inc` (векторная таблица терминала, который INCLUDE-ится из bios.asm).
- **Отображение Z80→8080:** `LD r,nn`→`MVI r,nn`; `LD r,r`→`MOV`; `LD r,(HL)`/`LD (HL),r`→`MOV`; `LD (HL),imm`→`MVI M,nn`; `LD HL/DE/BC/SP,nnnn`→`LXI`; `LD A,(addr)`/`LD (addr),A`→`LDA`/`STA`; `INC/DEC HL`→`INX/DCX H`; `PUSH/POP AF`→`PUSH/POP PSW`; `JP`→`JMP` (+`JZ/JNZ/JC/JNC`); `XRA/ANA/ORA A`; `XCHG`; **DI/EI сохранены** (у 8080 есть: 0xF3/0xFB). SIM/RIM (только 8085) не использовались.
- **Правка пользователя сохранена:** HELLO в верхнем регистре `RECOMPILED IN 8080-5 CI PROJECT (C) R2AKT` (на Микро-80 нижний регист = русская кодировка, вывод должен быть английским).
- **Верификация двумя тулчейнами** (8080-ci `assemble8080` — боевой прогон; `asw`+`p2bin` канонического клона — перекрёстная проверка), 6 вариантов: bios@DA00, bios@DB00, monterm, vt52term@F500, vt52term@F600, comheader:
  - `monterm`, `vt52term`×2, `comheader` — **байт-в-байт идентичны** поставочным бинам;
  - `bios`×2 — отличаются от поставочного `bios.bin` **только 19 байтами регистра HELLO** (смещение 0x245..0x265) — намеренная правка пользователя;
  - вывод `asw` **байт-в-байт идентичен** выводу 8080-ci на всех 6 вариантах.
- **Боевой прогон всего набора 8080-ci:** дизассемблер (JMP/MVI M/DAD/XCHG/DI/JZ–JNZ — корректные мнемоники и цели), эмулятор + трассировщик (синтетическая 8080-программа, 34 шага до HLT, точное финальное состояние), линковщик (2 CP/M-модуля с EXPORT/IMPORT, релокации разрешены, map-файл сгенерирован).
- **Выявленные пробелы 8080-ci** (к сведению для обновления родного проекта): не поддерживаются `IFNDEF`/`SET`/`BINCLUDE`; инлайн-комментарий после голого `IF` ломает вычисление условия; условие `IF` по EQU-символам ассемблера даёт 0 (нужны литералы); hex с суффиксом H требует ведущую цифру (`0C3H`, а не `C3H`); заполнение `DS` зависит от `#target` (bin→0x00, rom→0xFF). Наблюдение по линковщику: при origin≠0 размер образа раздувается заполнением (`max(size, origin+max(org+size))`).
- **Инструмент:** `tools/verify_intel_conversion.py` — воспроизводимая верификация в репозитории (сборка 6 вариантов, сравнение с поставочными бинами, опциональный `--asw` кросс-чек, спот-проверки дизассемблера/эмулятора/линковщика). Запуск: `python tools/verify_intel_conversion.py --asw` → **ИТОГ: PASS**.
- **Пересборка артефактов (после побайтового совпадения):** `tools/rebuild_bins_from_intel.py` пересобрал `bin/{bios,biosDB00,monterm,vt52term,vt52termf600}.bin` из конвертированных исходников (8080-ci + asw-кросс-чек — побайтово идентично). `bios.bin`/`biosDB00.bin` теперь содержат HELLO верхним регистром (sha256 `dad2dd4c…` / `2d680722…`); терминальные бинарники (monterm/vt52term×2) не изменились. Манифест `ref_micro80/github/manifest.json` обновлён (38 файлов, включая новый `inc/vt52term.inc`; поле provenance `local_rebuild_intel8080`). Образ квазидиска пересобран (`build_quasidisk.py`, 10/10 PASS + headless-boot PC=0x1518): `cpm_packed.img` = `images/micro80_cpm.img`, sha256 `2bad24c8…` (ранее `950ad026…`); изменена только секция BIOS (регистр HELLO @ 0xDC44). comheader.asm — шаблон COM-заголовка (без именованного бина; проверен структурно).

## Ветка main — стабильная поставка

**Поставка CP/M (коммит `6fefc1c`):**
- Ядро: BIOS (sign-on `*MikrO/80* CP/M 2.2` + отметка перекомпиляции), BDOS, CCP (копирайт DRI сохранён), загрузчик, терминал VT-52.
- Все обязательные утилиты: STAT, PIP, ED, SUBMIT, LOAD, ASM, DDT, SYSGEN + машинно-зависимые CH, DUMP, ROMDISK, BASIC, POWER, PWRETOOL.
- MS-DOS-вставка убрана из `comheader.asm` — чистый COM @0100H.
- Манифест `ref_micro80/github/manifest.json` пересобран (37 файлов, sha256+provenance).

**Образ квазидиска — полная сборка (обновлено 2026-12-18, `tools/build_full_image.py`):**
- Два артефакта (схема 2026-12-18): `images/micro80_cpm_full.img` — образ квазидиска, РОВНО 262144 Б = 4 банка × 64 КиБ (дорожки 0–255) со ВСЕМИ 19 программами конфигурации C1 (13 базовых + DDT/M80/L80/LIB80/F80/FORLIB; 92 блока данных = 184 КиБ), sha256 `496e7d2b…`; и `images/micro80_cpm_ram.img` — RAM-образ базовой CP/M, 65536 Б (вектор `JP DA00`@0, CCP@C400/BDOS@CC00/BIOS@DA00/TERM@F500, EK_ADR@F75A=E800, каталог @1800 из 19 записей, данные 1..20 @2000, ALV@DC07 + DPB dks=123 @DB75), sha256 `98e163d4…`. Банка RAM-образа внутри квазидиска НЕТ.
- Раскладка (геометрия C1: дорожка t = 6 + 2N, файл-банк = floor(t/64), офсет = (t mod 64) × 0x400, блок 2048 Б; загрузчик `load_image_file` раскладывает файл-банки 0–3 в драйвер-банки 1–4 — SETTRK: дорожки 0–63→FD/банк 1, 64–127→FB/банк 2, 128–191→F7/банк 3, 192–255→EF/банк 4): файл-банк 0 — WBOOT CCP@0x0000 + BDOS@0x0800 (дорожки 0–5), каталог @0x1800, данные блоков 1..28; банк 1 — данные 29..60; банк 2 — данные 61..92; банк 3 — свободный запас (дорожки 192–255). Цепочка загрузки: монитор ROM → RAM-образ (профиль file= / flat-load PC=0) → BIOS BOOT (sign-on) → CCP «A>» → квазидиск через SETTRK/READ/WRITE.
- Верификация: `tools/build_full_image.py` — 19/19 PASS (размеры/вектор/система/EK_ADR/ALV/DPB, каталог 19 программ, WBOOT, round-trip блоков из банков, headless boot sign-on + «A>» + DIR — все 19 имён; + запись manifest); отчёт `artifacts/coordinator/CPM_FULL_IMAGE/full_image_report.json`. `tools/integration_smoke_test.py` — 14/14 PASS; `tools/build_boot_image.py` — 6/6 PASS (boot-only вариант `images/micro80_cpm_boot.img`, sha `f081a2e8…`).
- DDT вошёл в каталог как отдельный .COM (C1); DDT-модули присутствуют также в `bin/` (DDT0MOV.bin, DDT1ASM.bin, DDT2MON.bin). 32-байтовый загрузчик `images/micro80_cpm_boot0.bin` — legacy-артефакт (в новой схеме не используется: RAM-образ грузится напрямую).

**Полный образ + тест выполнения (коммит `19d2979`, пересобран):**
- `cpm_full.img` (14 программ в каталоге) + headless-тест — 9/9 PASS (с пропатченным CCP).

**Тесты:**
- `tools/cpm_update_smoke.py` — структурная + функциональная + ISA: **16/16 PASS**.
- `tools/cpm_full_image_test.py` — полный образ + выполнение: **9/9 PASS**.
- `tools/build_quasidisk.py` — упакованный образ: **10/10 PASS** (включая headless-boot).
- `tools/cpm_launch_test.py` — запуск .COM через BDOS: **16/16 PASS**.
- `tools/cpm_unknown_cmd_test.py` — поведение при неизвестной команде: **9/9 PASS**.
- `tools/cpm_scenario_chain_test.py` — **сквозной сценарий** в одной сессии (cold start → `A>` → DIR → внешний .COM → неизвестная команда → DIR снова): **13/13 PASS** (новый в аудите 2026-12-15).
- `tools/verify_audit_chain.py` — **побайтовая цепочная верификация** «исходник→бинарник→сборка→образ→профиль» без эмулятора (каталог BDOS, патч CCP, ccpC500, манифест): **17/17 PASS** (новый в аудите 2026-12-15).

> **Глубокий аудит 2026-12-15** (`docs/CPM_DEEP_AUDIT_20261215.md`): свежие прогоны всех тестов на обеих ветках, цепочная верификация, каталог образов, дефекты по приоритету и блокеры. Поставочный образ воспроизводим (SHA `2bad24c8…` после пересборки из исходников Intel 8080; на момент аудита `950ad026…`), future-профиль проверен содержательно (10 устройств + boot до CCP); блокеры — квазидиск future-пути (не поддерживается DeviceFactory) и драйв доп. устройств guest-BIOS (design stage).

## Ветка cpm-future — богатая платформа (коммит `048e876` + слияние main)

Профиль `profiles/micro80_future.toml` (проверен содержательно — `verify_future_profile.py` 9/9, см. аудит `docs/CPM_DEEP_AUDIT_20261215.md`; прежняя vacuous-проверка `PC=0x38; devices=[]` заменена):
- База: CP/M 2.2 (квазидиск-загрузка, как micro80_cpm; образ `images/micro80_cpm.img` — исправленная сборка).
- Устройства: **i8259** (контроллер прерываний, 0x10), **i8253** (таймер/PIT, 0x14), **cf_ide** (CF IDE8, 0x20), **i512vi1** (RTC 512ВИ1/К512ВИ1, 0x30), **i8251** (USART + свой 8253, 0x50), **i16550** (UART с FIFO, 0x60), **am9511** (FPU/APU, 0x70).
- LPT 82C11 (0x80) — задел под кастомное устройство (в ci-app нет модуля).
- Дизайн: `docs/CPM_FUTURE_PLATFORM.md` (BIOS-слой по Alteration Guide; путь к CP/M 3 при росте ограничений).
- **Слияние main (2026-12-15):** ветка содержит исправленный ccp.bin, каталог в формате BDOS, все новые инструменты и образы; `verify_future_profile.py` прогнан после слияния.

## Инструменты и данные

- `tools/`: `apply_cpm_update.py`, `build_quasidisk.py`, `build_full_image.py` (полный образ 256 КиБ + RAM-образ), `cpm_full_image_test.py`, `cpm_update_smoke.py`, `sync_micro80_cpm.py`, `update_ref_manifest.py`, `verify_future_profile.py`, `cpm_launch_test.py`, `cpm_unknown_cmd_test.py`, `diag_ccp_disasm.py`, `patch_ccp_staddr.py`, `verify_third_party_image.py`, `verify_third_party_unknown_cmd_fix.py`, `verify_intel_conversion.py` (двойной тулчейн 8080-ci + asw для конвертированных исходников).
- Данные: `ref_micro80/github/` (выборка + манифест; ccp.bin пропатчен на входе сборки), клон `C:\xerj-data\micro-80-cpm-git`, образы `images/`, профили `profiles/`.
- Документация: `docs/CPM_REQUIRED_PROGRAMS.md`, `docs/CPM_OPEN_SOURCES_AND_VERSION.md`, `docs/CPM_MATERIALS_ANALYSIS.md`, `docs/CPM_WORKABILITY_REPORT.md`, `docs/CPM_UNKNOWN_CMD_FIX_20261215.md`, `docs/CPM_UNKNOWN_CMD_CROSSCHECK_20261215.md`, `docs/CPM_COM_LAUNCH_CROSSCHECK_20261214.md`, `CHAT_PROMPT.md`, `OPCODE_REFERENCE.md` (обязательный источник ISA).
- Навыки: `.agents/skills/cpm-delivery-verify/SKILL.md` (конвейер поставки, дополнен поведенческими проверками CCP/BDOS), `.agents/skills/cpm-binary-patch-verify/SKILL.md` (цикл исправления дефекта в бинарнике: дизассемблер → идемпотентный патч → пересборка → динамический тест → демо «до/после» → фиксация), `smallc-platform-smoke` (smoke .COM/bare).

## Открытые источники CP/M 2.2 (исследование)

- **cpm.z80.de** — оригинал CP/M 2.2 (242K source, 2002) + ASM source (60K).
- **brouhaha/cpm22** — реформат Эрика Смита под кросс-ассемблер AS (используется; клон + индекс `cpm22-official`).
- **ivop/cpm22-from-source** (2024) — современный сборочный харнесс из оригинальных DRI-исходников (Linux): BDOS (patch1 deblocking) + CCP + PL/M-приложения + ASM + сторонние (MLOAD/SD) + NOSRC (HEXCOM/LIB).
- **Patch 01 (deblocking)** — definitive-патч 2.2, включён. CP/M 2.2 Alteration Guide (1979) — аппаратная среда настраивается в BIOS.
- «Максимум поколения»: дополнить MOVCPM/MLOAD/SD/LIB/HEXCOM (источники ivop/DRI).

## Рекомендация по версии

**Магистраль main — CP/M 2.2** (стабильна, проверена, оба дефекта исправлены). **Отдельная ветвь cpm-future** для богатой платформы: устройства (прерывания/таймер/RTC/CF IDE/USART/UART/FPU) — уровень BIOS, переносим в 2.2 или CP/M 3. При росте ограничений 2.2 (размер диска, банкинг, spooling) — путь к CP/M Plus (3); BIOS-слой переиспользуем.

## Git / xerj

- Ветки: `main` (поставка + образы + тесты + фиксы), `cpm-future` (богатая платформа; слита с main — содержит фиксы).
- Бандлы: `C:\xerj-data\backups\cp-m-2026-12-16-full-image-final.bundle` (обе ветки main + cpm-future после полного образа 512 КиБ: код + образы + документация + лог переиндексации xerj + манифест; verify okay, полная история). Предыдущие бандлы (`cp-m-2026-12-16-full-image.bundle` — без лога xerj, `cp-m-2026-12-15-boot-image.bundle`, `cp-m-2026-12-15-cleanup.bundle`, `cp-m-2026-12-15-portability.bundle` и др.) сохранены.
- xerj: проект проиндексирован (префикс `cpm`, сервер localhost:9200 активен); переиндексация после конвертации, пересборки Intel 8080, пересборки boot-образа и полного образа 512 КиБ (логи `artifacts/coordinator/DEEP_AUDIT_20261215/xerj_index_intel8080.log`, `xerj_index_intel8080_rebuild.log`, `xerj_index_boot_image.log`, `artifacts/coordinator/CPM_FULL_IMAGE/xerj_index_full_image.log` — 690 файлов/15132 записей/16 датасетов, ok=true, exit=3); отчёт `docs/CPM_DEEP_AUDIT_20261215.md` и секция конвертации находятся поиском `xerj search --prefix cpm` («Глубокий аудит CP/M», «мнемоники Intel 8080»); клон (`micro80-cpm`), cpm22-brouhaha (`cpm22-official`).

## Следующие шаги

1. **cpm-future:** BIOS-слой богатой платформы (обработка прерываний i8259, таймер i8253, RTC i512vi1, CF IDE); интерактивный прогон с вводом команд (клавиатура: press/release + settle).
2. **main:** интеграция MOVCPM/MLOAD/SD/LIB/HEXCOM; опционально — отдельный ddt.com (модули DDT уже в `bin/`); полный образ 256 КиБ вмещает все 19 программ C1, файл-банк 3 (дорожки 192–255) — резерв под рост.
3. **Общее:** OCR скан-PDF репозитория (PLM-80 Manual, ASM.pdf) для полноты поиска; интерактивная приёмка (sign-on/DIR/загрузка .COM с клавиатуры) с учётом known-ограничения декодирования строк клавиатуры Radio-86RK (строки 0/1/2/4 при one-hot-скане монитора — обход через layout_file + settle-печать).

## Очистка проекта (2026-12-15)

Удалён избыточный дубликат `ci-app/` (побайтово идентичен git-submodule `8080-5-CI-App/`, которым пользуются `tools/`); остальное — часть CP/M-архива. `manifest.json` актуализирован (400 файлов с категориями по роли). Выполнены переиндексация xerj (префикс `cpm`; лог `artifacts/coordinator/DEEP_AUDIT_20261215/xerj_index_cleanup.log`) и бандл `C:\xerj-data\backups\cp-m-2026-12-15-cleanup.bundle` (main + cpm-future, verify okay).