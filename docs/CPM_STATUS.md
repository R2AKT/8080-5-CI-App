# Статус проекта CP/M для Микро-80 / Intel 8080

**Дата:** 2026-12-13 · **Ветка main** (стабильная поставка) · **Ветка cpm-future** (богатая платформа)

## Кратко

CP/M 2.2 реконструирована для Микро-80 / i8080-5 CI. Поставка completa: ядро (BIOS/BDOS/CCP/загрузчик/терминал) + все обязательные утилиты, sign-on восстановлен, MS-DOS-вставка убрана, образ квазидиска упакован (64 КиБ, без дублей блоков), протестирован на эмуляторе 8080-ci. Ветка `cpm-future` подготовлена под богатую платформу (прерывания/таймер/RTC/CF IDE/USART/UART/FPU).

## Ветка main — стабильная поставка

**Поставка CP/M (коммит `6fefc1c`):**
- Ядро: BIOS (sign-on `*MikrO/80* CP/M 2.2` + отметка перекомпиляции), BDOS, CCP (копирайт DRI сохранён), загрузчик, терминал VT-52.
- Все обязательные утилиты: STAT, PIP, ED, SUBMIT, LOAD, ASM, DDT, SYSGEN + машинно-зависимые CH, DUMP, ROMDISK, BASIC, POWER, PWRETOOL.
- MS-DOS-вставка (переходный блок «can't be executed under MS-DOS») убрана из `comheader.asm` — чистый COM @0100H.
- Манифест `ref_micro80/github/manifest.json` пересобран (37 файлов, sha256+provenance).

**Образ квазидиска (коммит `1a34f14`):**
- `artifacts/coordinator/CPM_QUASIDISK_PACKED/cpm_packed.img` — ровно 64 КиБ, чистая пересборка (без дублей аллок-блоков), приоритет исходным файлам GitHub.
- Каталог: 10 программ (CH/DUMP/ROMDISK/PWRETOOL приоритет + STAT/PIP/ED/SUBMIT/LOAD/SYSGEN). Система: CCP@C400/BDOS@CC00/BIOS@DA00/TERM@F500, вектор JP DA00, каталог@1800 (CP/M 2.2).
- Не вошло (превышение 64 КиБ): ASM (нужно 4 блк), BASIC (12 блк), DDT (из частей), POWER (14848 Б).

**Полный образ + тест выполнения (коммит `19d2979`):**
- `cpm_full.img` (14 программ в каталоге) + headless-тест на эмуляторе (загрузка CP/M, каталог, готовность к выполнению программ) — 9/9 PASS.

**Тесты:**
- `tools/cpm_update_smoke.py` — структурная + функциональная + ISA-проверка: **16/16 PASS**.
- `tools/cpm_full_image_test.py` — полный образ + выполнение: **9/9 PASS**.
- `tools/build_quasidisk.py` — упакованный образ: **8/8 PASS** (включая headless-boot).

## Ветка cpm-future — богатая платформа (коммит `048e876`)

Профиль `profiles/micro80_future.toml` (проверен загрузкой, VERIFY_OK):
- База: CP/M 2.2 (квазидиск-загрузка, как micro80_cpm).
- Устройства: **i8259** (контроллер прерываний, 0x10), **i8253** (таймер/PIT, 0x14), **cf_ide** (CF IDE8, 0x20), **i512vi1** (RTC 512ВИ1/К512ВИ1, 0x30), **i8251** (USART + свой 8253, 0x50), **i16550** (UART с FIFO, 0x60), **am9511** (FPU/APU, 0x70).
- LPT 82C11 (0x80) — задел под кастомное устройство (в ci-app нет модуля).
- Дизайн: `docs/CPM_FUTURE_PLATFORM.md` (BIOS-слой по Alteration Guide; путь к CP/M 3 при росте ограничений).

## Инструменты и данные

- `tools/`: `apply_cpm_update.py`, `build_quasidisk.py`, `cpm_full_image_test.py`, `cpm_update_smoke.py`, `sync_micro80_cpm.py`, `update_ref_manifest.py`, `verify_future_profile.py`.
- Данные: `ref_micro80/github/` (выборка + манифест), клон `C:\xerj-data\micro-80-cpm-git`, образы `images/`, профили `profiles/`.
- Документация: `docs/CPM_REQUIRED_PROGRAMS.md` (реестр программ), `docs/CPM_OPEN_SOURCES_AND_VERSION.md` (открытые источники + рекомендация версии), `docs/CPM_MATERIALS_ANALYSIS.md` (анализ материалов), `CHAT_PROMPT.md` (промпт чата; OPCODE_REFERENCE.md обязателен), `OPCODE_REFERENCE.md` (единый источник ISA).
- Навык: `.agents/skills/cpm-delivery-verify/SKILL.md` (конвейер проверки поставки).

## Открытые источники CP/M 2.2 (исследование)

- **cpm.z80.de** — оригинал CP/M 2.2 (242K source, 2002) + ASM source (60K).
- **brouhaha/cpm22** — реформат Эрика Смита под кросс-ассемблер AS (используется; клон + индекс `cpm22-official`).
- **ivop/cpm22-from-source** (2024) — современный сборочный харнесс из оригинальных DRI-исходников (Linux): BDOS (patch1 deblocking) + CCP + PL/M-приложения + ASM + сторонние (MLOAD/SD) + NOSRC (HEXCOM/LIB).
- **Patch 01 (deblocking)** — definitive-патч 2.2, включён. CP/M 2.2 Alteration Guide (1979) — аппаратная среда настраивается в BIOS.
- «Максимум поколения»: дополнить MOVCPM/MLOAD/SD/LIB/HEXCOM (источники ivop/DRI).

## Рекомендация по версии

**Магистраль main — CP/M 2.2** (стабильна, проверена). **Отдельная ветвь cpm-future** для богатой платформы: устройства (прерывания/таймер/RTC/CF IDE/USART/UART/FPU) — уровень BIOS, переносим в 2.2 или CP/M 3. При росте ограничений 2.2 (размер диска, банкинг, spooling) — путь к CP/M Plus (3); BIOS-слой переиспользуем.

## Git / xerj

- Ветки: `main` (поставка + образы + тесты), `cpm-future` (богатая платформа).
- Бандл: `C:\xerj-data\backups\cp-m-2026-12-11.bundle` (обе ветки, verify okay).
- xerj: проект проиндексирован (префикс `cpm`), клон (`micro80-cpm`), cpm22-brouhaha (`cpm22-official`).

## Следующие шаги

1. **cpm-future:** BIOS-слой богатой платформы (обработка прерываний i8259, таймер i8253, RTC i512vi1, CF IDE); интерактивный прогон с вводом команд.
2. **main:** при необходимости добавить невошедшие программы (ASM/BASIC/DDT/POWER) за счёт уплотнения или расширения образа; интеграция MOVCPM/MLOAD/SD/LIB/HEXCOM.
3. **Общее:** OCR скан-PDF репозитория (PLM-80 Manual, ASM.pdf) для полноты поиска; интерактивная приёмка (sign-on/DIR/загрузка .COM с клавиатуры).