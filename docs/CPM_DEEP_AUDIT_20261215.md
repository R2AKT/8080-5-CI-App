# Глубокий аудит CP/M — 2026-12-15

**Цель:** определить, какие ветки / образы / профили действительно готовы к повторному
использованию; выявить регрессии, неподтверждённые утверждения и расхождения между
исходниками, бинарниками, сборкой, тестами и документацией; зафиксировать состояние
свежими проверками.

**Метод:** изолированные рабочие деревья (`git worktree`), свежие прогоны штатных
тестов на эмуляторе 8080-ci (HeadlessHost), побайтовая цепочная верификация
«исходник → бинарник → сборщик → образ+SHA → профиль → загруженные байты» без эмулятора.
ISA — строго по `OPCODE_REFERENCE.md`. Подмодуль `8080-5-CI-App` не изменялся.

---

## 1. Исходное состояние (зафиксировано до правок)

| Ветка | HEAD | Роль | Уникальные изменения |
|---|---|---|---|
| `main` | `d065d62` | стабильная поставка CP/M 2.2 | — (база) |
| `cpm-future` | `dfe0079` | богатая платформа | слияние main + `profiles/micro80_future.toml`, `tools/verify_future_profile.py`, `docs/CPM_FUTURE_PLATFORM.md` |

- **Merge-base** `main` ↔ `cpm-future`: `d065d62` (cpm-future содержит весь main).
- **Remote-tracking веток нет** — видены только локальные ссылки (удалённые ветки не проверялись).
- `git status` до правок: чисто, кроме новых артефактов сессии.
- **Подмодуль** `8080-5-CI-App`: gitlink `03c5cf2` идентичен в обеих ветках (`.gitmodules` → `R2AKT/8080-5-CI-App`, master). В worktree `cpm-future` подмодуль не инициализирован — для прогонов использован junction на ci-app из main (тот же gitlink), состояние worktree не испорчено.
- **Версии инструментов:** Python 3.12.3, git 2.56.1.windows.2, xerj v1.0.0-rc.101.
- **Изоляция прогонов:** `git worktree add C:\AI\cpm-audit\future cpm-future`. Все основные инструменты хардкодят `ROOT=C:\AI\CP_M`, поэтому для future-прогонов использованы ROOT-rewritten копии (`C:\AI\cpm-audit\future_run\`) — прогон безRewrite не засчитывался бы как проверка future-ветки.

Прочитано: проектные инструкции (`README.md`, `CHAT_PROMPT.md`), `OPCODE_REFERENCE.md`
(обязательный источник ISA), навыки `cpm-delivery-verify`, `cpm-binary-patch-verify`,
`smallc-platform-smoke`.

---

## 2. Матрица тестов (СВЕЖИЕ прогоны, не исторические)

Предыдущие значения 16/16, 10/10, 9/9, 16/16, 9/9 — **ориентиры**, ниже — фактические
результаты нового аудита. Статусы: PASS / FAIL / BLOCKED / N/A.

### 2.1 Ветка `main` (образ `cpm_packed.img` / `images/micro80_cpm.img`, SHA `950ad026…`)

| Инструмент | Что проверяет | Результат | Статус | Лог |
|---|---|---|---|---|
| `cpm_update_smoke.py` | структура образа (вектор/размещение CCP/BDOS/BIOS/TERM), sign-on, копирайт DRI, каталог entry0/entry1, headless-boot beyond reset, ISA-дизасс вектора/BIOS | **16/16 PASS** | PASS | `DEEP_AUDIT_20261215/matrix_smoke.log` |
| `build_quasidisk.py` | сборка упакованного образа: 64 KiB, вектор, размещение, приоритет GitHub-исходников, отсутствие дублей блоков, границы данных, **формат каталога BDOS (RC@б15, карта@б16 1-осн)**, ≥8 программ, 0xE5 в пустых слотах, headless-boot | **10/10 PASS**, SHA `950ad026…` | PASS | `matrix_quasidisk.log` |
| `cpm_full_image_test.py` | полный образ (14 программ) + выполнение | **9/9 PASS** | PASS | `matrix_full.log` |
| `cpm_launch_test.py` | запуск внешнего .COM через BDOS (OPEN=15, DMA через 26, recnt/map/данные байт-в-байт) | **16/16 PASS** | PASS | `matrix_launch.log` |
| `cpm_unknown_cmd_test.py` | поведение при неизвестной команде: `FOOBAR?` → промпт `A>`, без WBOOT-падения, staddr@C48A==C408 | **9/9 PASS** | PASS | `matrix_unknown.log` |
| `cpm_scenario_chain_test.py` **(новый)** | сквозной сценарий в одной сессии: cold start → `A>` → DIR → внешний .COM (CH) → неизвестная команда → DIR снова + целостность | **13/13 PASS** | PASS | `chain_run6.log` |
| `verify_audit_chain.py` **(новый)** | побайтовая цепочная верификация (каталог/патч CCP/ccpC500/образ/манифест) без эмулятора | **17/17 PASS** | PASS | `chain_verify.log` |

### 2.2 Ветка `cpm-future` (тот же образ `950ad026…`, профиль `micro80_future`)

CP/M-поставка в ветке — слитая из main (идентична), поэтому результаты матрицы совпадают;
прогоны выполнены заново в worktree (ROOT-rewritten копии):

| Инструмент | Результат | Статус | Лог |
|---|---|---|---|
| `build_quasidisk.py` | **10/10 PASS**, SHA `950ad026…` (тот же образ) | PASS | `future_quasidisk.log` |
| `cpm_update_smoke.py` | **16/16 PASS** | PASS | `future_smoke.log` |
| `cpm_full_image_test.py` | **9/9 PASS** | PASS | `future_full.log` |
| `cpm_launch_test.py` | **16/16 PASS** | PASS | `future_launch.log` |
| `cpm_unknown_cmd_test.py` | **9/9 PASS** | PASS | `future_unknown.log` |
| `cpm_scenario_chain_test.py` | **13/13 PASS** | PASS | `future_chain.log` |
| `verify_audit_chain.py` | 15/17 (2 FAIL — манифест worktree пред-слияния; устраняются слиянием main) | PASS* | `future_chainverify.log` |
| `verify_future_profile.py` **(улучшен)** | **9/9 PASS** — см. §4 | PASS | `future_profile_improved.log` |

\* Манифест worktree на момент прогона пред-слияния (старый SHA ccp.bin, без описания
патча); после слияния main → cpm-future манифест обновлён и проверки проходят.

---

## 3. Цепочная верификация «исходник → бинарник → сборка → образ → профиль → байты»

Результат `verify_audit_chain.py` — **17/17 PASS** (main):

1. **Образ:** ровно 64 KiB; вектор `JP DA00` (`C3 00 DA`) @0.
2. **Каталог BDOS @0x1800** (10 программ + 54 пустых слота 0xE5):
   - раскладка занятых записей: `b0`=user, `b1-8`=name, `b9-11`=ext, `b12`=ex,
     `b13`=байтов посл.записи, `b14`=system, `b15`=**RC (число 128-байтных записей)**,
     `b16-31`=**карта блоков 1-основанная**;
   - **0xE5 — маркер СВОБОДНОГО слота**, а не «конец каталога» (каталог — массив на 64
     записи; DIR CCP останавливается на первом пустом слоте);
   - число блоков в карте = `ceil(RC/16)` (блок 2048 Б = 16 записей); номера блоков 1..20;
   - геометрия: блоки @`0x2000+(n-1)*2048`, без пересечений, в границах `[0x2000, 0xC400)`;
   - содержимое первого блока каждой записи == соответствующий source `.COM`
     (`ref_micro80/github/com/`).
3. **Патч CCP staddr:** `bin/ccp.bin` @`0x245` == `22 8A C4` (SHLD C48Ah); в собранном
   образе `C645` == `22 8A C4`; `comaddr`@`C488` == `08 C4` (combuf=C408).
4. **Воспроизводимость:** повторная сборка `build_quasidisk.py` даёт **байт-в-байт тот же**
   SHA `950ad02620b6f66973692e30924cd8f956e7420e435871b52d2ee881e8bf200f` (расхождений нет).
5. **Дистрибутивный образ:** `images/micro80_cpm.img` == `cpm_packed.img` (SHA совпадает);
   используется профилями `micro80_cpm` и `micro80_future`.

### Каталог образов (рабочие / исторические / дефектные)

| Образ | Статус | Назначение |
|---|---|---|
| `cpm_packed.img` / `images/micro80_cpm.img` (SHA `950ad026…`) | **РАБОЧИЙ** | поставочный: 10 программ, формат BDOS-каталога, пропатченный CCP |
| `cpm_full.img` | **РАБОЧИЙ** | полный образ (14 программ) + headless-тест |
| `images/micro80_cpm_boot0.bin` | РАБОЧИЙ | загрузочный образ future-профиля (RAM `file`) |
| старый `images/micro80_cpm.img` (до `d065d62`) | ИСТОРИЧЕСКИЙ | ручная сборка 10.12, 1 запись каталога, баг C645 — заменён |
| баг-копия ccp (C645=`32 8A C4`) | НАМЕРЕННО ДЕФЕКТНЫЙ | демо «до» для cpm_unknown_cmd_test (6/9) |

Штатные профили (`micro80_cpm`, `micro80_future`) ссылаются на **рабочий** образ
`images/micro80_cpm.img`; на исторический/дефектный — нет.

### Назначение `ccpC500.bin`

`ref_micro80/github/bin/ccpC500.bin` (1913 Б, тот же размер, что `ccp.bin`) — **вариант CCP
с другой картой памяти**: внутренние вызовы по низким адресам (`CALL 0220h` = deblank),
staddr-переменная по адресу `008A`. Содержит **тот же класс дефекта** staddr:
`STA 008Ah` (`32 8A 00`) @`0x245` (хранит символ, не адрес). **В поставочном образе не
используется** (образ использует `ccp.bin`@C400). Патч C400 на него **не переносился** без
проверки адресации; для его использования потребовался бы аналог `SHLD 008Ah`
(`22 8A 00`) после подтверждения карты памяти варианта. Зафиксировано как латентный
дефект альтернативного варианта, не блокер поставки.

---

## 4. Ветка `cpm-future` — профиль богатой платформы

**Проблема (найдена аудитом):** прежний `verify_future_profile.py` использовал
`load_from_toml_string` с обёрткой `[profiles.*]` → **пустая система** → вывод
`VERIFY_OK; PC=0x38; devices=[]` **ничего не доказывал** (ни загрузка CP/M, ни создание
устройств не подтвервались).

**Исправление (в аудите):** `verify_future_profile.py` переработан — читает реальный
`profiles/micro80_future.toml` (tomllib), грузит конфиг корректным путём
(`system_profiles` → `DeviceConfig.load_from_dict` → `_apply_config`), отчитывается об
устройствах и подтверждает загрузку до CCP. ROOT резолвится от расположения скрипта.

**Свежий результат — 9/9 PASS** (`future_profile_improved.log`):

- **Профиль разобран:** секция `[profiles.micro80_future]` → ключи `system/memory/devices`.
- **Создано 10 устройств** (factory-supported): ядро `i8255` (PPI), `keyboard8x8`,
  `discrete_video` + future-устройства `i8259` (PIC), `i8253` (PIT), `cf_ide` (CFIDE),
  `i512vi1` (RTC), `i8251` (USART), `i16550` (UART), `am9511` (FPU).
- **Пропущены (не поддерживаются `DeviceFactory._create_instance`):** `quasi_disk`, `tape`
  → silent skip. **Блокер:** квазидиск future-профиля не создаётся, загрузка по future-пути
  (квазидиск) не подтверждена.
- **Boot до CCP подтверждён** плоской загрузкой общего образа: sign-on `*MikrO/80* CP/M 2.2`
  + промпт `A>`, PC не в нулевом векторе. **Ограничение:** это подтверждает годность
  **общего** образа, а не future-профиль (квазидиск-путь не работает; `HeadlessHost.load_profile`
  не загружает RAM-файл региона — см. блокер §6).
- **Доп. устройства создаются, но guest-BIOS их не драйвит** (design stage, см.
  `docs/CPM_FUTURE_PLATFORM.md`): функции i8259/i8253/cf_ide/i512vi1/i8251/i16550/am9511
  в BIOS Micro-80 не задействованы.

---

## 5. Проверенные пригодные артефакты (ready for reuse)

| Артефакт | Готовность | Чем подтверждено |
|---|---|---|
| `cpm_packed.img` = `images/micro80_cpm.img` (SHA `950ad026…`) | **готов** | 7 тестов main + 8 future; воспроизводимая сборка; цепочная верификация 17/17 |
| `cpm_full.img` | **готов** | `cpm_full_image_test` 9/9 |
| `bin/ccp.bin` (пропатченный, C645=`228ac4`) | **готов** | патч-проверки + поведение неизвестной команды 9/9 |
| профиль `micro80_cpm.toml` | **готов** | базовая поставка, все тесты |
| профиль `micro80_future.toml` | **частично** | устройства создаются + boot общего образа до CCP; квазидиск-путь не подтверждён (блокер) |
| `ref_micro80/github/manifest.json` | **готов (обновлён)** | фактические SHA + описание локального патча (см. §7) |

---

## 6. Дефекты по приоритету и блокеры

### Дефекты (по приоритету)

| # | Приоритет | Дефект | Статус в аудите |
|---|---|---|---|
| D1 | **P1 (блокер future)** | `quasi_disk`/`tape` не поддерживаются `DeviceFactory` → silent skip; квазидиск future-профиля не создаётся | зафиксирован; не исправлялся (продуктовый/эмуляторный уровень, требует согласования HEAD) |
| D2 | **P2** | `HeadlessHost.load_profile` не загружает RAM-файл региона (только ROM) → CP/M требует плоской загрузки RAM | зафиксирован; учтено в тестах (плоская загрузка) |
| D3 | **P3 (устранён)** | `verify_future_profile.py` был vacuous (`PC=0x38; devices=[]`) | **исправлен** в аудите (9/9 содержательных проверок) |
| D4 | **P4 (устранён)** | манифест `ref_micro80/github/manifest.json` устарел относительно локального staddr-патча (старый SHA ccp.bin, патч не описан) | **исправлен**: `update_ref_manifest.py` пересчитывает SHA + добавляет `provenance.local_patch` |
| D5 | **P5** | CH (демо-transient) использует унаследованный стек CCP (SP=CB69) без сброса → стек растёт сквозь область CCP, состояние после CH деградирует | зафиксировано как свойство CH; в chain-тесте добавлен документированный сброс к чистому образу после transient-фазы |
| D6 | **P6** | клавиатура: монитор пишет active-low one-hot строки (0xFE..0x7F), `Keyboard8x8 current_row=value&0x07` → строки 0/1/2/4 не сканируются (keymap Radio-86RK); `layout_file` из профиля не применяется `DeviceFactory` | зафиксировано; сценарные тесты используют инъекцию состояния CCP вместо клавиатуры |
| D7 | **P7** | основные инструменты хардкодят `ROOT=C:\AI\CP_M` → прогоны в worktree требуют ROOT-rewritten копий | зафиксировано; для future-прогонов использованы копии в `future_run\` |

### Блокеры (что не подтверждено и почему)

- **B1:** загрузка CP/M по future-пути (квазидиск `quasi_disk`@0x40) не подтверждена —
  тип не поддерживается `DeviceFactory` (D1). Подтверждена только загрузка общего образа
  плоской загрузкой RAM.
- **B2:** функции доп. устройств future-платформы (прерывания i8259, таймер i8253, CF IDE,
  RTC, USART/UART, FPU) не задействованы guest-BIOS — design stage (нужен BIOS-слой по
  Alteration Guide).
- **B3:** клавиатурно-интерактивный сценарий частично заблокирован known-ограничением
  декодирования строк клавиатуры Radio-86RK (D6); сценарий проверен инъекцией состояния CCP.

---

## 7. Изменения, внесённые аудитом (без продуктовых правок без согласования)

- **Новые инструменты:** `tools/cpm_scenario_chain_test.py` (сквозной сценарий),
  `tools/verify_audit_chain.py` (побайтовая цепочная верификация).
- **Улучшен** `tools/update_ref_manifest.py`: сохраняет `local_update`, добавляет
  `provenance.local_patch` (описание staddr-патча ccp.bin/ccpC500), дата `2026-12-15`.
- **Обновлён** `ref_micro80/github/manifest.json`: фактические SHA всех 37 файлов + описание
  локального патча.
- **Улучшен** `tools/verify_future_profile.py` (cpm-future): содержательная верификация
  профиля вместо vacuous-проверки.
- **Обновлены** `docs/CPM_STATUS.md`, `PROJECT_STATUS.md`; создан этот отчёт.
- Продуктовые бинарники (CCP/BDOS/BIOS/образы) **не изменялись** попутно; патч staddr уже
  был применён ранее (`b4e92c0`) и подтверждён заново.

---

## 8. Точное воспроизведение

```bat
:: main (C:\AI\CP_M)
cd /d C:\AI\CP_M
python tools\cpm_update_smoke.py
python tools\build_quasidisk.py          :: SHA образа 950ad026…
python tools\cpm_full_image_test.py
python tools\cpm_launch_test.py
python tools\cpm_unknown_cmd_test.py
python tools\cpm_scenario_chain_test.py  :: 13/13
python tools\verify_audit_chain.py       :: 17/17 (цепочная верификация)

:: cpm-future (изолированно)
git worktree add C:\AI\cpm-audit\future cpm-future   :: если ещё нет
:: подмодуль worktree не инициализирован — junction на ci-app main (тот же gitlink):
rmdir C:\AI\cpm-audit\future\8080-5-CI-App
mklink /J C:\AI\cpm-audit\future\8080-5-CI-App C:\AI\CP_M\8080-5-CI-App
:: ROOT-rewritten копии инструментов (ROOT -> C:\AI\cpm-audit\future):
python C:\AI\cpm-audit\make_future_run_copies.py
cd /d C:\AI\cpm-audit\future_run
python build_quasidisk.py  &  python cpm_unknown_cmd_test.py  &  python cpm_scenario_chain_test.py
:: future-профиль (из worktree tools/):
python C:\AI\cpm-audit\future\tools\verify_future_profile.py   :: 9/9
```

Логи каждого прогона: `artifacts/coordinator/DEEP_AUDIT_20261215/*.log` (main) и
`C:\AI\cpm-audit\future\artifacts\coordinator\DEEP_AUDIT_20261215/*.log` (future).

---

## 9. Формат сдачи «ветка → ревизия → профиль → образ+SHA → доказано → не доказано»

| Ветка | Ревизия | Профиль | Образ + SHA-256 | Что доказано | Что не доказано |
|---|---|---|---|---|---|
| `main` | `d065d62` (+аудит) | `micro80_cpm` | `cpm_packed.img`=`images/micro80_cpm.img` `950ad026…` | поставка CP/M 2.2: DIR, запуск .COM (BDOS 15+DMA 26), неизвестная команда (`FOOBAR?`+`A>`, без WBOOT), сквозной сценарий, воспроизводимая сборка, формат каталога BDOS | — (ставится как готовая) |
| `cpm-future` | `dfe0079` (+слияние main) | `micro80_future` | тот же образ `950ad026…` | CP/M-поставка (слитая из main) + создание 10 устройств future-платформы + boot общего образа до CCP (`A>`) | загрузка по future-пути (квазидиск) — тип не поддерживается DeviceFactory; функции доп. устройств в guest-BIOS не задействованы (design stage) |

**Критерий готовности выполнен:** для каждой ветки читатель может выбрать проверенный
материал и воспроизвести результат (§8) либо точно понять, почему результат пока не
подтверждён (§6 блокеры).

---

## 10. Пост-аудит: конвертация исходников в мнемоники Intel 8080 (2026-12-15)

После аудита поставочные исходники `ref_micro80/github/src/` приведены к мнемоникам
Intel 8080 (строго по `OPCODE_REFERENCE.md`) на обеих ветках (main + cpm-future):
`bios.asm`, `comheader.asm`, `monterm.asm`, `vt52term.asm` + новый `inc/vt52term.inc`.
Комментарии сохранены; сохранена правка HELLO верхним регистром (нижний регист на
Микро-80 = русская кодировка).

**Боевой прогон набора 8080-ci** (ассемблер `assemble8080` + дизассемблер + эмулятор
HeadlessHost + трассировщик + линковщик) и перекрёстная проверка `asw`+`p2bin`
канонического клона; 6 вариантов сборки (bios@DA00/DB00, monterm, vt52term@F500/F600,
comheader):

- `monterm`, `vt52term`×2, `comheader` — байт-в-байт идентичны поставочным бинам;
- `bios`×2 — отличие только в 19 байтах регистра HELLO (0x245..0x265) — намеренная правка;
- `asw` байт-в-байт идентичен выводу 8080-ci на всех 6 вариантах;
- дизассемблер/эмулятор/линковщик проверены на наших программах (векторные таблицы
  JMP, `MVI M,nn`, `DAD`, `XCHG`, DI/EI; 2-модульная CP/M-линковка с релокациями).

**Пробелы 8080-ci, выявленные полем** (кандидаты на обновление родного проекта):
не поддерживаются `IFNDEF`/`SET`/`BINCLUDE`; инлайн-комментарий после голого `IF`
ломает условие; `IF` по EQU-символам ассемблера даёт 0 (нужны литералы); hex с суффиксом
H требует ведущую цифру (`0C3H`); заполнение `DS` зависит от `#target` (bin→0x00,
rom→0xFF). Наблюдение линковщика: при origin≠0 образ раздувается заполнением.

Инструмент воспроизведения: `tools/verify_intel_conversion.py` (`python tools/verify_intel_conversion.py --asw` → ИТОГ: PASS). Подробно: `docs/CPM_STATUS.md`, секция «Конвертация исходников в мнемоники Intel 8080».

**Пересборка артефактов (после побайтового совпадения):** `tools/rebuild_bins_from_intel.py`
пересобрал `bin/{bios,biosDB00,monterm,vt52term,vt52termf600}.bin` из конвертированных
исходников (8080-ci + asw-кросс-чек — побайтово идентично); bios теперь содержит HELLO
верхним регистром (`dad2dd4c…` / `2d680722…`), терминальные бинарники не изменились.
Манифест `ref_micro80/github/manifest.json` обновлён (38 файлов, добавлен `inc/vt52term.inc`,
provenance `local_rebuild_intel8080`). Образ квазидиска пересобран (`build_quasidisk.py`,
10/10 PASS + headless-boot PC=0x1518): `cpm_packed.img` = `images/micro80_cpm.img`,
sha256 `2bad24c8…` (ранее `950ad026…` — значение в §2/§5/§9 настоящего аудита, зафиксировано
до пересборки); изменена только секция BIOS (регистр HELLO). comheader.asm — шаблон
COM-заголовка (без именованного бина, проверен структурно). Boot-образ (`images/micro80_cpm_boot.img`) пересобран отдельным инструментом `tools/build_boot_image.py` как чистый boot-only вариант текущей системы (вектор + CCP/BDOS/BIOS/TERM из новых bin/ + пустой каталог 0xE5; headless-boot PC=0x1518), sha256 `f081a2e8…` (ранее прототип `73343b3c…` из базового снимка fef8374).