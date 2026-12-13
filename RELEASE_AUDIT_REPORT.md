# ОТЧЁТ ПРЕДРЕЛИЗНОГО АУДИТА i8080-5 CI

**Кандидат:** `4009c34` («Ленточный виджет «магнитофон»…») | **Версия:** 2.1.16 (build 20261111, version.py)
**Дата:** 2026-12-11 | **Среда:** Windows, Python 3.12, PySide6, PyInstaller 6.21.0
**Основание:** RELEASE_AUDIT_TASKS.md (задания A–H). вне области: OPCODE_REFERENCE.md (M), ASM_FOR_TEST/rom.asm + timer.asm (untracked).

## Вердикт

```
4009c34 | 2.1.16 | NO-GO | E-1: в релизном пакете отсутствуют images/ и layouts/ —
профили micro80_cpm и full деградируют молча (CP/M не грузится) |
локальная сборка 76.8 МБ + headless-смоук 15 с ALIVE + состав пакета по build.yml:34,65,96 |
владелец проекта | пересборка с images/+layouts/ и подтверждённая загрузка micro80_cpm из пакета
```

P0 не обнаружено. Подтверждён 1×P1 (E-1), 6×P2, 7×P3.

## Результаты по заданиям

| Задание | Итог | Ключевое доказательство |
|---|---|---|
| A — Tape (данные + форматы) | PASS с находками | round-trip обоих форматов (test_tape_widget 44/44); A-1/A-2/A-3 ниже |
| B — Micro-80 CP/M | PASS | test_cpm_boot 54/54 (boot PC=0000→bank0→RAM→'A>', DIR+DUMP, векторы JP DA00/C727/CC11/DA7E) |
| C — CPU/ассемблер/дизассемблер/линкер | PASS | test_8085 44/44 через gateway; 8080/8085 пересекающиеся опкоды, SIM/RIM, cpu-switch |
| D — GUI/профили/локализация | PASS с находкой | GUI smoke PASS; i18n 565/565 ключей EN=RU; DeviceFactory «tape» device_config.py:201,331-333; D-1 ниже |
| E — Build/distribution | FAIL (P1) | E-1 ниже; версия version.py==pyproject 2.1.16; LICENSE/INSTALL.md/logo.png есть; frozen chdir i8080_CI.py:11-12 |
| F — Тест-гейтвей | PASS с находками | полный прогон: 41 файл, 1162 passed / 0 failed / 0 errors; F-1/F-2/F-3 ниже |
| G — Документация/кодировки/provenance | PASS с находками | manifest.json: rev 58eef422 + sha256 всех компонентов; источник prokushev/micro-80-cpm назван в micro80_cpm.toml и LICENSE-SUPPLEMENT.md; G-1…G-4 ниже |
| H — Синтез | NO-GO | блокер E-1 (P1) |

## Находки

### P1

**E-1** | `.github/workflows/build.yml:34,65,96`, `.github/workflows/build-linux.yml:39`, `build_linux.sh:32` | ожидание: релизный пакет содержит все каталоги, на которые ссылаются профили → факт: копируются только `profiles/` + `roms/` + документы; `images/` (cf_ide.bin, micro80_cpm.img, micro80_cpm_boot.img, micro80_cpm_boot0.bin) и `layouts/` (micro80.json, radio86rk.json) отсутствуют | влияние: в frozen-приложении профиль `micro80_cpm` грузится с пустой RAM и пустым квазидиском (device_config.py `_load_ram_file` OSError→`{}`, quasi_disk.py:139-143 OSError→пустой банк) — CP/M не стартует без диагностики; `full` — без cf_ide.bin; смоук-тест прошёл только потому, что дефолтный профиль `empty` (main_window.py:138) не требует images/ | мин. следующая проверка: добавить `images` и `layouts` в `cp -r` всех трёх jobs + build_linux.sh; пересобрать; запустить пакет и переключиться на micro80_cpm (вектор JP DA00, 'A>' на экране).

### P2

**A-1** | `modules/io/tape.py:67` (`idx = 8*(self._r//17) + (self._r%17)//2`) | ожидание: marker-sync режим (TapeReadByte A≥0x80, использует CHANGER для verify-чтений) возвращает прочитанный байт → факт: формула настроена на паттерн 17-чтений/байт; при переменном числе чтений marker-режима occur 1-битный сдвиг окна: для 0x19 получен 0x0C (= 0x19>>1; диагностический прогон: 83 чтения, инверсия тактов 0/1) | влияние: verify-чтения CHANGER (MVI A,0FF; CALL 042A) читают искажённые данные | мин. проверка: юнит-тест marker-sync на известной последовательности (записать 0x19, прочитать A=0xFF, сверить результат).

**A-2** | `tests/test_tape_widget.py` | ожидание: покрытие протокола устройства TapePort → факт: покрыты только форматы (round-trip Micro80/Radio86, КС) и UI-виджет; 17-чтений/байт и marker-sync не тестируются | влияние: A-1 не был бы обнаружен регрессиями | мин. проверка: добавить device-protocol тест (write→read цикл через TapePort.io_read/io_write).

**A-3** | `profiles/radio86rk.toml:33-46` | ожидание: Радио-86РК — один из двух anunciрованных машин в виджете «магнитофон» → факт: в профиле устройства i8255/keyboard8x8/i8275, tape отсутствует; виджет из профиля радио-86РК недоступен (форматы и КС в tape_format.py:213 корректны и протестированы) | влияние: сценарий обмена для Радио-86РК недостижим из штатного профиля | мин. проверка: добавить `[[profiles.radio86rk.devices]] type="tape"` + смоук открытия виджета.

**D-1** | `tests/test_system.py:2-3`, `tests/test_system_profiles.py:2-3`, `tests/test_config.py:3-5`, `tests/test_system_integration.py:2-3` | ожидание: тесты запускаемы напрямую (`python tests\test_X.py`) → факт: импорт `modules.*` без настройки sys.path; прямой запуск падает ModuleNotFoundError (реальный exit≠0; прежний «EXIT=0» — артефакт parse-time расширения %ERRORLEVEL% в cmd) | влияние: три из четырёх тестов не запускаются ни напрямую, ни (кроме test_system_integration, run_tests.py:30) через гейтвей | мин. проверка: добавить `sys.path.insert(0, …parent…)` по образцу test_tape_widget.py:16; включить три теста в run_tests.py.

**F-1** | `run_tests.py` (весь файл, финал без `sys.exit`) | ожидание: гейтвей возвращает ненулевой код при провале → факт: статус определяется только подсчётом иконок ✅/❌/✦ и подстрокой 'Error' в выводе; returncode subprocess не проверяется; скрипт всегда завершается 0 | влияние: CI и скрипты-обёртки не увидят регрессию по коду выхода; тест, упавший без маркеров, проходит как OK | мин. проверка: `sys.exit(1)` при failed>0 или errors>0 + проверка result.returncode.

**G-1** | `LICENSE-SUPPLEMENT.md` (§2: «Образ не включается в коммит… до проверки лицензии») vs `git ls-files images/` | ожидание: документация и репозиторий согласованы → факт: `images/micro80_cpm.img` закоммичен (3011f0b), хотя upstream prokushev/micro-80-cpm не имеет LICENSE (формально all-rights-reserved) | влияние: публичная раздача репозитория затрагивает неурегулированные права | мин. проверка: решение владельца — либо обновить supplement (образ в коммите, статус лицензии указан), либо снять образ из коммита.

### P3

**A-3b/E-2** | `i8080_CI.spec` vs build.yml | spec (upx=True) не используется CI (CLI-флаги `--onefile --optimize 2`) — дрейф конфига сборки; console=True — консольное окно у GUI (косметика).
**F-2** | `run_tests.py:15-38` | 21 из 62 тест-файлов не в гейтвее (test_bin_compare, test_roundtrip_256, test_gui_smoke, test_system*, test_config, test_mcp_client, test_assembler_*, test_map_* и др.); фильтр `os.path.isfile` молча скрывает удалённые файлы.
**F-3/G-4** | `README.md:330,336` («978 passed» — факт 1162), `README.md:334,340,344` (`python _run_all_tests.py` — файл отсутствует).
**G-2** | `LICENSE-SUPPLEMENT.md:25` | хеш образа a18d6842… ≠ фактический f6df04cd… (верный хеш в micro80_cpm.toml:58); supplement сам требует обновления хешей при замене образа.
**G-3** | `ASM_FOR_TEST/M33Z.MAC`, `M4RKT.MAC` | cp1251, не UTF-8 (незавершённая конвертация; .rom-бинарники не UTF-8 — это норма).
**E-4** | build.yml build-macos | имя артефакта `macos_universal2` при обычном `--onefile` на macos-latest — соответствие архитектуры не подтверждено (NOT RUN локально; проверить на runner).

## Проверенные факты (PASS-доказательства)

- Форматы ленты: Micro80Format (leader 0x00×8, marker E6, КС16) и Radio86Format (длина lo/hi, КС8 mod 256, has_load_address=False) — round-trip с именем и без, различение форматов, fuzzy-поиск, детект повреждения КС (test_tape_widget 44/44).
- CP/M: образ собран из компонентов prokushev/micro-80-cpm@58eef422; векторы JP DA00/C727/CC11/DA7E; quasi-disk 8×64K порт 40H; загрузчик 32 Б (собственный, MIT).
- Полный прогон гейтвея: 41 файл — 1162✅/0❌/0 errors; test_system_integration 63/63, test_tape_widget 44/44, test_8085 44/44.
- Frozen-сборка: `pyinstaller --onefile --optimize 2` → i8080_CI.exe 76.8 МБ, «Build complete»; headless-смоук (QT_QPA_PLATFORM=offscreen) — процесс жив 15 с, без tracebacks (единственное предупреждение — QFontDatabase про шрифты Qt, косметика).
- i18n: 565 уникальных ключей в каждой из секций EN и RU, расхождений нет.
- 13 профилей TOML; все referenc-ассеты (roms/, layouts/, images/) существуют в репозитории; DeviceFactory регистрирует type="tape" (device_config.py:201,331-333).
- Кодировки: 120 файлов UTF-8 OK в ASM_FOR_TEST/_ref_micro80; корневые .md/.toml/.py — все UTF-8.

## Действия перед релизом (приоритет)

1. **E-1 (P1):** добавить `images` и `layouts` в копирование release-пакета во всех jobs build.yml и build_linux.sh; пересобрать; подтвердить загрузку micro80_cpm из пакета.
2. **G-1/G-2:** урегулировать лицензию micro80_cpm.img (решение владельца) и актуализировать хеш в LICENSE-SUPPLEMENT.md.
3. **D-1/F-1/F-2:** sys.path в 4 тестах; тесты test_system/test_system_profiles/test_config в гейтвей; `sys.exit(1)` + проверка returncode в run_tests.py.
4. **A-1/A-2:** исправить 1-битный сдвиг marker-sync в tape.py:67; добавить device-protocol тест.
5. **A-3/F-3/G-4:** tape-устройство в radio86rk.toml; обновить README (1162 passed; _run_all_tests.py — удалить ссылку или добавить файл).

*Повторная приёмка после действий 1–2 (минимум) на обновлённом кандидате; полный прогон гейтвея + frozen-смоук с micro80_cpm.*