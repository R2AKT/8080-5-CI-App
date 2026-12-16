# SmallC / Intel 8080 — состояние на 2026-12-16

**P0 закрыт в проверенном объёме. P1 открыт; впереди P1–P7, это этапы, не число правок.** Первый релиз — [freestanding C90 для CP/M и голого Intel 8080](RELEASE_PROFILE.md), с документированным runtime, программной математикой и четырьмя расширениями: long long, _Bool, // и designated initializers. Соответствие C90 пока не заявляем.

## Принятые результаты

- [Чекпоинт T22](artifacts/coordinator/GIT_CHECKPOINT_P1_T22_20261207_1620/HEAD/NOTES.md): принятый EXE SHA-256 `17589764140990a08e26e184ba29c44a2b2dabc6ae0b5cbe449155ef8700a490`. Frozen117: **114 PASS, 3 UB, 0 FAIL, 0 NOTRUN**. [AUTO16, t42 и t4](artifacts/coordinator/P1_UNIFIED_TARGET_REPLAY_20261207_1845/HEAD/NOTES.md): 24 запуска и 30 compile-only на том же EXE. t22 принят отдельно. Пересекающиеся выборки не суммировать.
- [Legacy83](artifacts/coordinator/P1_LEGACY_DISPOSITION8_CURRENT_20261209_1444/HEAD/legacy83_ledger.json): **63 runtime PASS, 12 object-only PASS, 2 диагностики, 2 профильные пробы, 4 NOTRUN** (3 UB, 1 непереносимый). Все строки учтены, исторический baseline неизменен. ASM отдельно: t41/t43/t43b — только PASS_FLOW, t64shift_clean — воспроизведённый FAIL_FLOW.
- [Матрица M1](artifacts/coordinator/P1_MATRIX_REVISION_20261209_1556/HAND-C/MATRIX.md) принята как карта покрытия: UNKNOWN и пробелы не закрыты. Профиль уже выбран; заново его не согласовывать.
- [CP/M 2.2](artifacts/coordinator/P1_CPM_SMALLC_COM_20261209_1219/HEAD/NOTES.md): **10 PASS, 0 FAIL** на неизменённом empty8080. Реальный CCP загрузил SmallC .COM по 0100h, main вернул HL=42, настоящий BDOS вывел маркер, тёплый возврат и следующий DIR прошли. Это smoke, не приёмка всего runtime. Права на распространение гостевых бинарников не установлены.
- [Bare ROM/RAM](artifacts/coordinator/P1_BARE_MUTABLE_RUNTIME_20261208_1005/HEAD/NOTES.md): приняты изолированный старт от reset, копирование .data, очистка .bss и перенос 46 изменяемых областей runtime в RAM; проверены оба слова результата long после RET. Полный комплект шаблонов и физическое железо не приняты. Штатный micro80 не запускался; новый профиль с квазидиском — отдельная задача 8080-app, не блокер для empty8080.

## CP/M 2.2 — поставка и платформа (состояние на 2026-12-16)

**Стабильная поставка (ветка `main`):** CP/M 2.2 для Микро-80/i8080-5 CI — ядро (BIOS/BDOS/CCP/загрузчик/терминал) + обязательные утилиты; полный образ квазидиска `images/micro80_cpm.img` (SHA `4e1863cb…`, 512 КиБ = 8 банков × 64 КиБ, все 13 программ — CH/DUMP/ROMDISK/PWRETOOL/STAT/PIP/ED/SUBMIT/LOAD/ASM/POWER/SYSGEN/BASIC, каталог в формате BDOS, пропатченный CCP staddr; замещает минимальную 64 КиБ сборку SHA `2bad24c8…`). Воспроизводимая сборка `tools/build_full_image.py` (12/12 PASS: структура + round-trip сверка 13 программ + boot с DIR); свежие прогоны: smoke 16/16, quasidisk 10/10, full 9/9, launch 16/16, unknown-cmd 9/9, scenario-chain 13/13, chain-verify 17/17, integration-smoke 12/12. Исправление EK_ADR (2026-12-16): в банк 0 образа предзаполнена системная переменная EK_ADR@F75A=E800 (базовый адрес видеопамяти / позиция курсора VT52) — образ согласован с документированной картой памяти, контроль добавлен в сборщик (итог 12/12); sha256 `4e1863cb…`. Готово к повторному использованию.

**Экспериментальная платформа (ветка `cpm-future`):** профиль `micro80_future` — богатая платформа (i8259 PIC, i8253 PIT, cf_ide, i512vi1 RTC, i8251 USART, i16550 UART, am9511 FPU). Устройства создаются и общий образ грузится до CCP (`verify_future_profile.py` 9/9), НО квазидиск future-пути не поддерживается DeviceFactory и доп. устройства не драйвятся guest-BIOS (design stage). Отделено от стабильной поставки; слияние main уже в ветке.

Подробно: `docs/CPM_DEEP_AUDIT_20261215.md`, `docs/CPM_STATUS.md`.

## Блокеры и восстановление

- [Границы массивов](artifacts/coordinator/P1_ARRAY_BOUND_CONST_PREFLIGHT_20261209_2047/HEAD/NOTES.md): [3] выделяет 6 байт, [1+2] и [sizeof(double)] ошибочно отклоняются; [n] с переменной на уровне файла закономерно отвергается. [Проект вычислителя](artifacts/coordinator/P1_ARRAY_BOUND_ICE_DESIGN_20261209_2100/HEAD/NOTES.md) возвращён на доработку; патч не разрешён.
- [double](artifacts/coordinator/P1_DOUBLE_LAYOUT_WITNESS_20261209_1611/HEAD/NOTES.md): обычный sizeof(double)=8, sizeof(float)=4; нестандартный препроцессорный #if sizeof(double) даёт 4. Раздельные тракты; проверенные байты хранения не доказывают FP-арифметику. [stddef.h](artifacts/coordinator/P1_STDDEF_PREFLIGHT_20261209_1634/HEAD/NOTES.md) предварительно исследован, не добавлен. float.h тоже отсутствует; limits.h и stdarg.h требуют проверки контрактов.
- Открыты дефекты long: сравнение результата вызова, локальная инициализация, unsigned int → long. Непринятые варианты не применять. LLLF отдельно, доступность из C не подтверждена; AM9511 и hosted отложены.
- Git HEAD: `5c2fee42f9758b2ef3d2636ab13ea56e40355593`. Прежняя точка возврата: тег `smallc-p1-20261207-pre-platforms` → `ac0763c6bf01fa47a373d839ba8da0050ef9635e` и [bundle](artifacts/coordinator/PROJECT_SNAPSHOT_20261207_1950/HEAD/SNAPSHOT.bundle). Она не включает новые отчёты. Обновление документации — не новый Git-снимок; PLAN.md намеренно отличается от T22, индекс не менялся.

**Продолжить:** [PLAN.md](PLAN.md) и [итоги для перезапуска](artifacts/coordinator/SESSION_HANDOFF_20261209_2118/HEAD/NOTES.md). Компилятор и эмулятор при передаче состояния не запускались.

## Очистка проекта (2026-12-15)

Удалён избыточный дубликат `ci-app/` (побайтово идентичен git-submodule `8080-5-CI-App/`, которым пользуются инструменты `tools/`); остальное — часть CP/M-архива и платформы Small-C. Манифест `manifest.json` актуализирован: 400 файлов с категориями по роли (CP/M work artifacts / pinned CP/M replay input / platform context / historical SmallC CP/M runtime / reproduction or context / export notes). Структура CP/M-поставки и Small-C-платформы не изменилась.

## Переносимость путей, интеграция и лицензии (2026-12-15)

Из инструментов `tools/` убраны зашитые пути; общий модуль `tools/cpm_paths.py` определяет
рабочий каталог: `--root PATH` > `CPM_ROOT` > каталог запуска (по умолчанию). Внешние входы
(канонический клон upstream, область стороннего анализа, xerj-данные, кросс-ассемблер) —
через переменные окружения с кандидатами от корня и вежливой деградацией. Добавлены
интеграционные тесты: `integration_smoke_test.py` 12/12 (образ + профиль + платформа:
boot → sign-on → DIR/FOOBAR/CH) и `integration_portability_test.py` 6/6 (режимы root,
валидация, статический скан, параметризация). Регрессии: build 6/6 и 10/10 (образы
byte-идентичны), scenario-chain 13/13. Новый `LICENSE-SUPPLEMENT.md` — лицензии и
происхождение материалов (prokushev/micro-80-cpm — лицензия не заявлена, используется на
правах исходного репозитория; 8080-5-CI-App — MIT; Small-C — лицензия не заявлена).
Подробно: `README.md` (раздел «Переносимость путей, интеграция и лицензии»), `docs/CHANGES.md`.
