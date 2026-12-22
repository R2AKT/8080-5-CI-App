# NOTES — Квазидиск Микро-80 (электронный «квазидиск» из МПСиС №4, 1984)

Задача: реализовать и проверить квазидиск Микро-80 (8 банков × 64 КиБ, порт 40h),
**не меняя** рабочий профиль `micro80`. Только Intel 8080; опкоды сверены с
`OPCODE_REFERENCE.md`. Эталон: `github.com/prokushev/micro-80-cpm`,
rev `58eef42275a7a3beea98d4c4b96c431d0a8e63fc`.

---

## Статусы (итог)

| Компонент | Статус | Свидетельство |
|---|---|---|
| **Квазидиск** (8×64 КиБ, порт 40h) | ✅ **PASS** | `tests/test_quasi_disk.py` — 84/84; сектор 128 Б по схеме BIOS (PUSH/POP + MOV); baseline родного micro80 не изменился (17/17) |
| **Профиль `micro80_cpm`** | ✅ **PASS** | штатная загрузка `ComputerSystem.load_profile`; карта = upstream; монитор/клавиатура/видео сохранены; RAM расширена до 62 КиБ |
| **Загрузка CP/M** | ✅ **PASS** | `tests/test_cpm_boot.py` — 65/65 (схема 2026-12-18): RAM-образ грузится напрямую в регион RAM профиля (file=) → «A>»; образ квазидиска 256 КиБ разложен в драйвер-банках 1–4 (SETTRK: FD/FB/F7/EF); сценарий DIR (каталог 19 программ) + DUMP CH.COM (hex-дамп, возврат к «A>»); bus.reset() восстанавливает RAM-образ; CCP/BDOS **не** подменялись |
| **Ленточный интерфейс (магнитофон)** | ✅ **PASS** | `modules/io/tape.py` (TapePort, порт 01H); иерархия tape→PPI; побитовый протокол монитора IN/OUT 01H; инверсия в родителе (PPI); тест чтения/записи PASS |

---

## 1. Эталон и входные данные

Локальные копии эталона — в `_ref_micro80/` (+ `manifest.json`). Сторонние host EXE
не запускались; сторонние бинарники в коммит не включались (лицензия не проверялась).

SHA-256 входов (revision 58eef42):

| Файл | SHA-256 |
|---|---|
| `docs/mpsis.md` | `2e08546a0df15c4eaad40fb236eb4fe529e24450250b69a503641f3f57fb966f` |
| `Mikro-80.cfg` | `b6fccfa4199fd57f84f70b3d6d79dc1585efc2800238920863cf5de060e6c8d5` |
| `src/bios/bios.asm` | `f1d23acb788af108d5337b3e4152d29d7a72e6dfc830c95a69efb32599e10d55` |
| `inc/cfg.inc` | `a92e798d1e86e1ca4c09df9ca13dd6df3a94ae6b58b608adb81c7eb6a0c84ae7` |

Ключевые факты эталона (file:line):

- `docs/mpsis.md:19` — тип машинного цикла (**СТК**) по слову состояния CPU; стек-циклы
  (PUSH/POP и др.) дают признак СТК → разрешение дополнительной памяти.
- `docs/mpsis.md:25` — порт **40H** (регистр DD1); при запуске пишется **FFH** (доступ к
  доп. памяти запрещён).
- `docs/mpsis.md:27` — «0» в разряде + СТК → **БЛК ВЫХ** основной ОЗУ + **РАЗР N** банка;
  после операции снова пишется FFH.
- `docs/mpsis.md:29,33-39` — блок **64 КиБ**; геометрия НГМД: 64 дорожки × 8 секторов × 128 Б.
- `Mikro-80.cfg:10` — `port[40]=ramdisk.~pagemask`; `pc=F800`.
- `Mikro-80.cfg:14,17-19` — `mem1 size=F800` (основная RAM 0000–F7FF), `mem3 size=80000`
  (512 КиБ = 8 банков × 64 КиБ).
- `Mikro-80.cfg:58-70` — `ramdisk`: `map[0][0000-F7FF]=mem1`, `map[0][F800-FFFF].ro=bios`,
  `map[1..8][0000-FFFF]=mem3[...]` (8 банков).
- `Mikro-80.cfg:85-86` — `vid: mem=mem1[E800], mem2=mem1[E000]` (видеопамять в составе RAM).
- `bios.asm:387-409` (READ) — `SP=PHAD; OUT(40h,DSKN); 64×{POP DE; store E,D в DMA RAM};
  OUT(40h,0FFh); restore SP`.
- `bios.asm:422-443` (WRITE) — `SP=PHAD; OUT(40h,DSKN); 64×{read D,E из DMA RAM; PUSH DE};
  ENDI0 (OUT FF, restore SP)`.
- `inc/cfg.inc:8,11,14,17` — **CCP=0C400H, BDOS=0CC00H, BIOS=0DA00H, TERM=0F500H**; `VERS=22`.

---

## 2. Пробел интерфейса и opt-in решение

**Пробел (зафиксирован).** `MemoryBus.read(addr)/write(addr,value)` и CPU
`read_byte/write_byte` **не несут тип цикла**. Стековый доступ (PUSH/POP/XTHL/прерывание)
неотличим от обычного `MOV M,A` на уровне шины; адрес-vs-SP / текущий PC / имя программы
не используютелся как признак.

**Решение — минимальный opt-in интерфейс** (поведение по умолчанию прежнее):

- `MemoryBus.enable_stack_bank_routing(provider)` — включает маршрутизацию;
  `provider(addr, is_write) -> region|None` (`None` → основная карта).
- `MemoryBus.read_stack(addr)` / `write_stack(addr,value)` — при включённой маршрутизации
  и выбранном банке идут в банк; иначе **точь-в-точь** `read`/`write`.
- CPU: хелперы `_stack_read_byte` / `_stack_write_byte` используют `read_stack`/`write_stack`
  при включённой маршрутизации, иначе `read_byte`/`write_byte`. **Вся память не переключается
  на время инструкции** — маршрутизируется только стековый доступ.

При выключенной функции (`enable_stack_bank_routing` не вызван) `read_stack==read`,
`write_stack==write` — поведение CPU и шины не изменилось (проверено тестом 2.5 и baseline).

---

## 3. Реализация — адресный diff

### Изменённые файлы

| Файл | Строки | Изменение |
|---|---|---|
| `modules/memory/memory_bus.py` | 41–42 | атрибуты `stack_cycle_routing_enabled`, `_stack_bank_provider` |
| `modules/memory/memory_bus.py` | 126–133 | `enable_stack_bank_routing(provider)` |
| `modules/memory/memory_bus.py` | 135–146 | `read_stack(addr)` |
| `modules/memory/memory_bus.py` | 148–156 | `write_stack(addr,value)` |
| `i8080_emulator.py` | 208–218 | `_stack_read_byte(addr)` |
| `i8080_emulator.py` | 220–227 | `_stack_write_byte(addr,value)` |
| `i8080_emulator.py` | 229–234 | `push()` → `_stack_write_byte` (high при SP-1, low при SP-2) |
| `i8080_emulator.py` | 236–241 | `pop()` → `_stack_read_byte` (low при SP, high при SP+1) |
| `i8080_emulator.py` | 514–521 | **XTHL** (0xE3) → `_stack_read_byte`/`_stack_write_byte` |
| `i8080_emulator.py` | 1415–1418 | **прерывание** — сохранение PC → `_stack_write_byte` |
| `modules/config/device_config.py` | 200 | `PORT_COUNTS["quasi_disk"]=1` (порт маски 40H) |
| `modules/config/device_config.py` | 321–323 | `_create_instance`: тип `quasi_disk` → `QuasiDisk` |
| `modules/config/device_config.py` | `create_memory_region` (ветка `ram`) | `file=` → `cls._load_ram_file(file, start, end)` → начальное содержимое `RAMRegion` (без `file=` поведение прежнее) |
| `modules/config/device_config.py` | `_load_ram_file` (новый метод) | байты образа по адресам `start+i`; байты за концом региона пропускаются; при OSError — пустой dict |
| `modules/memory/memory_bus.py` | `RAMRegion.__init__` | снимок `initial_data = dict(self.data)` |
| `modules/memory/memory_bus.py` | `RAMRegion.reset` | `clear()` + восстановление из `initial_data` (образ перезапускается; для регионов без образа — прежнее поведение) |
| `modules/io/quasi_disk.py` | `load_bank_file(bank, path)` (новый метод) | предзагрузка образа из файла в банк (`load_bank`); при OSError банк остаётся пустым |
| `modules/config/device_config.py` | `create_device` (блок `quasi_disk`) | `file=` → `device.load_bank_file(0, path)` и `load_bank_file(1, path)` — образ CP/M предзагружается в банки 0 и 1 квазидиска |

**Охват стековых циклов** (по документации, не только PUSH/POP): `push()`/`pop()`
используются CALL/RET/RST/условными CALL/RET (строки 715, 720, 741, 746, 756, 764, 770),
поэтому они покрыты автоматически; **XTHL** — отдельный путь чтения+записи (514–521);
**прерывание** — отдельная запись PC (1415–1418). Все четыре пути идут через
`_stack_read_byte`/`_stack_write_byte`.

### Новые файлы

| Файл | Назначение |
|---|---|
| `modules/io/quasi_disk.py` | `QuasiDisk(IODevice)` — 8 банков × 64 КиБ, порт 40H |
| `profiles/micro80_cpm.toml` | отдельный профиль CP/M (образ на квазидиске, загрузчик в RAM) |
| `tests/test_quasi_disk.py` | тесты квазидиска (84 проверки) |
| `images/micro80_cpm.img` | образ CP/M-системы 64 КиБ в банках 0 и 1 квазидиска, собран из компонентов GitHub prokushev/micro-80-cpm @58eef422 (sha256 `2bad24c8…`) |
| `images/micro80_cpm_boot0.bin` | 32-байтовый загрузчик в RAM @0000 (копия банка 0 → основная карта; sha256 `9ef08374…`) |
| `tests/test_cpm_boot.py` | тест загрузки CP/M с квазидиска (34 проверки) |
| `LICENSE-SUPPLEMENT.md` | дополнение к лицензии (сторонний образ CP/M, загрузчик, эталонные входы) |

### Не изменялись (подтверждено SHA-256)

`modules/memory/banked.py` (`3642c1c4…`), `profiles/micro80.toml` (`c02700ca…`) —
рабочий профиль и банковые регионы не тронуты.

---

## 4. Дизайн квазидиска

- **8 независимых банков × 64 КиБ** (разрежённые dict-хранилища); представления банков —
  `RAMRegion` для шины.
- **Порт 40H** — регистр маски. Один порт (`PORT_COUNTS=1`).
- **Маски** (один нулевой бит → банк N): `FE→0, FD→1, FB→2, F7→3, EF→4, DF→5, BF→6, 7F→7`;
  **`FF` → перенаправление выключено** (стек в основную карту). По умолчанию `0xFF`
  (как при запуске ЭВМ, `docs/mpsis.md:25`).
- **Обычные чтения/записи и выборка инструкций** всегда идут в основную карту, даже когда
  банк выбран (маршрутизируется только стековый доступ). Проверено тестом 4.1.
- **Маски с несколькими нулевыми битами**: аппаратное поведение в документации **не описано**
  (docs описывает один «0» → один банк). **Симулятор их не поддерживает как отдельный режим**;
  детерминированно выбирает банк с **младшим нулевым битом** (соглашение, не выводимое из
  аппаратуры). Зафиксировано и проверено (тесты 1.3: `0xFC→0`, `0xF0→0`).
- **reset**: маска → `0xFF` (перенаправление выкл.), **содержимое банков СОХРАНЯЕТСЯ**
  (квазидиск — энергонезависимое хранилище). Отдельно `clear_banks()` для полной очистки.
  Проверено тестом 1.5.
- IO: `io_write(0x40,v)` задаёт маску; `io_read(0x40)` возвращает маску (выбор симулятора —
  чтение порта в docs не описано).

---

## 5. Профиль `micro80_cpm`

- Штатная загрузка: `ComputerSystem.load_profile("micro80_cpm")` → `DeviceConfig` →
  `_apply_config` (регионы + устройства + `register_to_bus`).
- **Сохранено из `micro80`**: монитор (ROM F800–FFFF, `roms/micro80_monitor.bin`),
  клавиатура (i8255 @0x04 + keyboard8x8, `port_invert`), дискретное видео.
- **Расширение RAM**: штатных 16 КиБ (0000–3FFF) недостаточно — CCP/BDOS/BIOS/терминал
  располагаются в C400–F7FF. Основная RAM расширена до **62 КиБ (0000–F7FF)**, что точно
  соответствует upstream `mem1 size=F800`.
- **Явное разрешение конфликта RAM vs видеопамять**: видеопамять символов (E800+) и
  атрибутов/курсора (E000+) **является частью** общей RAM 0000–F7FF (как upstream
  `vid: mem=mem1[E800], mem2=mem1[E000]`). `discrete_video` читает её через шину по
  `video_addr`/`attr_addr`. **Каждый адрес покрыт ровно одним регионом** — переопределений
  нет, порядок перекрывающихся регионов не используется; отдельный регион «Video RAM» не
  заводится намеренно.
- **Способ загрузки CP/M (реализованный путь — образ НА КВАЗИДИСКЕ, загрузчик в RAM)**:
  Образ CP/M-системы размещён в **банках 0 и 1 квазидиска** (`quasi_disk file=` →
  `QuasiDisk.load_bank_file(0/1, path)` — предзагрузка в оба банка при создании устройства). В RAM
  0000–F7FF загружается только 32-байтовый загрузчик `images/micro80_cpm_boot0.bin`
  по адресу 0000 (вектор сброса эмулятора PC=0000; `DeviceFactory._load_ram_file`).
  Загрузчик (Intel 8080, опкоды по OPCODE_REFERENCE.md): (1) `OUT 40h,0FEh` — выбрать
  банк 0 (стековые циклы → банк); (2) цикл `POP D / MOV M,E / INX H / MOV M,D / INX H /
  DCX B / MOV A,B / ORA C / JNZ` — скопировать банк 0020–F7FF в основную RAM (POP читает
  банк через стековый цикл, MOV пишет основную карту — обычный доступ); (3) `OUT 40h,0FFh`
  — выключить перенаправление; (4) `JMP 0DA00h` — передать управление BIOS образа
  (BOOT → SETUP → CCP «A>»). Тем самым образ CP/M **фактически лежит на квазидиске** и
  не подгружается целиком в RAM из дампа: в RAM попадает лишь загрузчик + копия образа,
  созданная загрузчиком через стековые циклы. CCP/BDOS **не** подменялись: в образе
  настоящие CCP/BDOS из `bin/` prokushev/micro-80-cpm rev 58eef422.
- **Ответ «нужен ли загрузчик»**: ДА — штатные средства монитора (консольный ввод/вывод,
  PPI-инициализация `OUT 04,8B`, командный цикл — `roms/micro80_monitor.bin`, `org 0F800h`)
  не знают о порт 40H квазидиска и не могут считать с него образ; поэтому нужен
  минимальный загрузчик в RAM (32 байта), использующий штатную маршрутизацию стековых
  циклов квазидиска (POP → банк). Монитор/клавиатура/видео сохранены в профиле **и
  используются** в сборке CP/M: консоль VT-52 (term.bin @F500) вызывает точки входа
  монитора ПЗУ (InputSymbol F803, GetKeyboardStatus F812), BIOS дергает ListCharFromC
  F80F (принтер), TapeWriteByte F80C / TapeReadByte F806 (лента), системную переменную
  EK_ADR @F75A=E800 (видеопамять). Монитор убирать НЕЛЬЗЯ.
- **Раскладка образа** (проверено байтами и рантаймом): 0000 — вектор `C3 00 DA`
  (JP DA00); C400 — CCP (`C3 27 C7`); CC00 — BDOS (6×00 + `C3 11 CC`, вход CC06);
  DA00 — таблица BIOS (15×JP + `MVI A,FF; RET`: BOOT DA7E, WBOOT DA36, VT52_CST F506,
  VT52_CI F503, VT52_CO F500, ListCharFromC F80F, TapeWriteByte F80C, TapeReadByte
  F806, …); F500 — TERM (`C3 49 F5`); EK_ADR @F75A = `00 E8` (E800 LE — адрес
  видеопамяти); диск: каталог @1800 (дорожка 6; записи 32 Б: EX[0]=0, FN[1:9]=имя
  ljust(8), FT[9:12]=расширение ljust(3), USR, RC@15=число записей, ALV[16:30]=номера
  блоков; свободная запись — первый байт 0xE5; блок 0 занят каталогом, первый блок
  данных = 1), утилиты CH.COM/DUMP.COM/ROMDISK.COM/PWRETOOL.COM, данные @2000 (дорожка
  8+, блоки по 2048 Б). DISKDEF (Micro-80): diskdef 0,1,8,1,2048,229,64,32,6 (bls=2048,
  ofs=6 системных дорожек, dir=64, cks=32). DIR — встроенная intrinsic-команда CCP (не
  DIR.COM): каталог «A: » + записи (name.ljust(9)+ext, раздел « : », 4/строку). Точки
  входа CP/M (настраивает BIOS-рутина GOCPM при загрузке): 0000 = WARM BOOT (JMP WBOOT,
  повторный вход), 0005 = ВХОД BDOS (JMP BDOS, номер функции в регистре C); .COM-программа
  штатно выходит RET в CCP (вызвавшего через CALL 0100) или JMP 0000 (warm boot). Монитор ПЗУ F800–FFFF в образ не входит (он в ROM-регионе
  профиля) и подключается через JP-трамплины BIOS (F803/F809/F80C/F80F/F812…).
- **Происхождение образа и лицензия**: `images/micro80_cpm.img` (65536 байт) собран
  ИЗ КОМПОНЕНТОВ репозитория prokushev/micro-80-cpm rev 58eef422 (= HEAD main, 2025-09-23,
  последняя открытая ревизия — обновление не требуется): `bin/ccp.bin` (`497430be…`),
  `bin/bdos.bin` (`9b15e719…`), `bin/bios.bin` (`847df9e1…`), `bin/term.bin` (`030475b1…`)
  + утилиты `com/` (CH, DUMP, ROMDISK, PWRETOOL) по стандартной раскладке CP/M 2.2 (см.
  выше). Host EXE из `tools/` не запускались. **Исправлен СТАНД .COM** (CH/DUMP/ROMDISK):
  JMP в заголовке `0100: EB 40 EB C3 lo hi` указывал прямо в цикл копии, пропуская сетав-а
  релокатора (3×LXI: src/dst/count) — копия шла с произвольными регистрами CCP (runaway
  copy, экран-мусор). Фикс: цель JMP = адрес сетав-а (цикл копии − 9 Б): dump `C3 5E 02`,
  ch `C3 88 04`, romdisk `C3 84 01`. SHA-256 образа (после патча СТАНДов):
  `2bad24c82b66607af98d8645393c5266936387adf8dda896a35ee5056380a46c`.
  В корне указанной ревизии upstream **нет файла LICENSE** — лицензия не проверена, образ
  используется только локально и не коммитится в репозиторий до проверки лицензии.
- **Альтернативный (родной) путь, не реализован**: монитор (ROM F800, `JMP F81B`) грузит
  CP/M с ленты (`cas`, tape-recorder) либо ROM-диска (`romdisk.rom`); WBOOT догружает
  CCP+BDOS с дорожек квазидиска. Носители в проекте отсутствуют — это не блокер запуска
  CP/M (образ системы в банках 0 и 1 квазидиска), но зафиксирован как незакрытый компонент.
- **Роль квазидиска при загрузке**: образ использует собственную RAM-дисковую область
  (каталог @1800, данные @2000); квазидиск (порт 40H) остаётся расширенным хранилищем профиля — маска по
  умолчанию FF (стековые циклы в основную карту), выбор банка FE..7F направляет в банк
  стековые циклы (проверено `test_quasi_disk.py` независимо от загрузки CP/M).

---

## 6. Тесты — `tests/test_quasi_disk.py` (84/84) + `tests/test_cpm_boot.py` (54/54)

Опкоды машинного кода сверены с `OPCODE_REFERENCE.md` (MOV D,M=0x56, MOV E,M=0x5E,
MOV M,D=0x72, MOV M,E=0x73, MOV M,A=0x77, MOV A,M=0x7E, PUSH D=0xD5, POP D=0xD1,
DCX H=0x2B, INX H=0x23, DCR B=0x05, JNZ=0xC2, LXI H=0x21, LXI SP=0x31, MVI A=0x3E,
MVI B=0x06, OUT=0xD3, SHLD=0x22, LHLD=0x2A, DAD SP=0x39, SPHL=0xF9, XTHL=0xE3, HLT=0x76).

| Раздел | Покрыто |
|---|---|
| 1. QuasiDisk (unit) | все 8 масок → банки 0–7; FF → выкл; несколько нулевых бит (соглашение); reset (маска→FF, RAM сохранён); load/read/write bank; read/write_sector; clear_banks |
| 2. MemoryBus | маршрутизация вкл; write_stack→банк при выбранном банке; основная карта не тронута; все 8 масок (изоляция); FF→основная карта; выкл — read_stack==read |
| 3. CPU+шина сектор | **WRITE** 128 Б (источник→банк, схема BIOS): точные байты `bank[0x2000+j]==P[j]`; соседние области банка/RAM неизменны; SP восстановлен. **READ** (roundtrip): `main[0x3000+j]==P[j]`; банк не изменён; SP восстановлен |
| 4. CPU | обычный доступ (MOV M,A / MOV A,M / выборка инструкций) в основную карту при активном банке; **XTHL** обмен HL со стеком (банк); **прерывание** — сохранение PC в банк |
| 5. Профиль | `micro80_cpm` загружается; содержит квазидиск; маршрутизация вкл; Monitor ROM |

Секторный тест (схема BIOS, 128 Б):
- **WRITE**: `LXI SP,0x2080; LXI HL,0x307F; MVI B,0x40; цикл{MOV D,M; DCX H; MOV E,M;
  DCX H; PUSH DE; DCR B; JNZ}; OUT 40h,FF; восстановить SP` → `bank[0x2000+j]=P[j]`.
- **READ**: `LXI SP,0x2000; LXI HL,0x3000; MVI B,0x40; цикл{POP DE; MOV M,E; INX H;
  MOV M,D; INX H; DCR B; JNZ}; OUT 40h,FF; восстановить SP` → `main[0x3000+j]=P[j]`.
- Сохранение/восстановление SP через `SHLD/LHLD/SPHL` (аналог `OLDSP` в BIOS).

### 6b. `tests/test_cpm_boot.py` — загрузка CP/M с квазидиска (54/54 PASS)

Профиль загружается штатно (`ComputerSystem.load_profile("micro80_cpm")` + `connect_cpu`).
Консоль — VT-52: вывод в видеопамять E800–EFFF (хелпер `video_text` читает её как текст),
ввод — клавиатура 8×8, подключённая к PPI (`type_key`/`type_string`: press_key → run →
release_key; обратная таблица RADIO86RK_KEYMAP). Ограничение шагов: boot 450000 (копия
банка ~31700 итераций ×2 Б + CCP), DIR 400000, DUMP 1500000, чанки `emu.run(20000)`; `run_to_stable` ждёт 5 стабильных кадров (завершение DUMP).

| Раздел | Покрыто |
|---|---|
| 1. Профиль, загрузчик, образ (34) | RAM 0000–F7FF с `file=`загрузчика; загрузчик в RAM @0000 (`3E FE D3 40`); образ в банках 0 И 1 квазидиска: вектор `C3 00 DA`, CCP @C400 `C3 27 C7`, BDOS @CC00 (6×00+`C3 11 CC`), BIOS @DA00 `C3 7E DA` + VT-52/монитор-трамплины в таблице BIOS, TERM @F500 `C3 49 F5`, EK_ADR @F75A `00 E8`; каталог @1800 «CH COM»(RC=8)/«DUMP COM»(3)/«ROMDISK COM»(2)/«PWRETOOL COM»(14) + свободная запись 0xE5; монитор ПЗУ цел; RAM C400 до загрузки пуста; QuasiDisk и Keyboard в devices; маршрутизация вкл; маска FF |
| 2. Загрузка (8) | PC=0000 → загрузчик копирует банк 0 → RAM → «A>» в видео E800; после загрузки RAM C400=CCP, DA00=BIOS, F500=TERM (копии); банки 0 и 1 не изменены копированием; маска возвращена в FF |
| 3. Сценарий DIR + DUMP (3) | от «A>»: `DIR` (intrinsic CCP) → каталог одной строкой `A: CH COM : DUMP COM : ROMDISK COM : PWRETOOL COM`; `DUMP CH.COM` → hex-дамп запатченного СТАНД (первая строка `0000 EB 40 EB C3 88 04` = JMP 0x0488 сетав-а релокатора) → штатный возврат к новому «A>» (RET в CCP, не зависание); Enter=(7,4) |
| 4. Целостность и reset (9) | маска FF; банки 0 и 1 по-прежнему с образом; монитор цел; `bus.reset()` → загрузчик @0000 восстановлен, RAM C400 пуста, банки 0 и 1 сохранены (QuasiDisk.reset сохраняет банки), маска FF |

---

## 7. Baseline родного micro80 (до/после правки)

`_baseline_before.json` (до) и `_baseline_after.json` (после) — запуск нативного micro80
(PC=F800, 500 инструкций). Сравнение **17/17 полей совпало** → поведение при выключенной
функции не изменилось:

- `memory_map`, `devices`, `rom_head_F800`, `rom_checksum` (`0xC9ED`=51693) — идентичны.
- `run`: executed=500, cycles=3483, halted=false, A=E8, BC=001F, DE=E035, HL=E835,
  SP=F7F3, PC=FED1, first_opcodes — идентичны.

**Повторная верификация после правок CP/M** (`_baseline_check.py` → `_baseline_after2.json`,
exit 0): снова **17/17 полей совпало** — добавление `file=` в RAM-регион и снимок
`initial_data` в `RAMRegion` не изменили поведение родного профиля (его RAM без `file=`:
`initial_data={}`, reset эквивалент прежнему `clear()`).

---

## 8. Команды и коды возврата

| Команда | Код | Результат |
|---|---|---|
| `python tests/test_quasi_disk.py` | 0 | 84/84 PASS |
| `python tests/test_cpm_boot.py` | 0 | 54/54 PASS (образ из компонентов GitHub на квазидиске + загрузчик в RAM; сценарий DIR + DUMP CH.COM с возвратом к «A>») |
| `python _baseline_after.py` | 0 | baseline 17/17 совпало (после правок квазидиска) |
| `python _baseline_check.py` | 0 | baseline 17/17 совпало (повторно после правок CP/M/квазидиска) |
| `python run_tests.py` | 0 | 40 файлов OK, 1099 проверок, 0 провалов (вкл. test_cpm_boot 34, test_quasi_disk 84) |
| `python tests/test_system_profiles.py` * | 0 | 55 PASS |
| `python tests/test_config.py` * | 0 | 50 PASS |
| `python tests/test_system.py` * | 0 | 53 PASS |

\* при `PYTHONIOENCODING=utf-8` (тесты печатают ✅/❌). Регрессий нет.

---

## 9. SHA-256 локальных файлов после правки

| Файл | SHA-256 | Статус |
|---|---|---|
| `i8080_emulator.py` | `2d34d83a918f972988cb26f903085193d73227d75b694bf11957ddb6dbc36192` | изменён (квазидиск; + фикс `reset()`: io_ports не сбрасывается при подключённой шине — сохранение `_IOPortsAdapter`) |
| `modules/memory/memory_bus.py` | `d990156bb33b53ae15ff2d3b8e3f4b28f6a4d7e30473c6f70837f9cc683ac299` | изменён (маршрутизация стека + `RAMRegion.initial_data`) |
| `modules/config/device_config.py` | `44dbf46f365f9b1eb2e69338cba0ad30e65576a0b4b6d52cf7e7c7c6e75b06ac` | изменён (quasi_disk + `_load_ram_file` + блок `file=` квазидиска) |
| `modules/io/quasi_disk.py` | `bc656d7de6ccf8826ffd17962ba04b7d9ac4ae45de3b568550781bc25c9c6447` | новый (+`load_bank_file`) |
| `profiles/micro80_cpm.toml` | `590443a5dcae995d7af64917948cf47ca6c40ae249c4e91f868b99b3df8e692b` | изменён (образ из компонентов GitHub + VT-52 консоль; комментарии согласованы) |
| `i8080_ci/main_window.py` | `fd823d76467f365d1fa2f8d76b0d271ebdd09cd54fd9fa7b10280ab8549cb1c4` | изменён (GUI: seeding `mem_data` из всех регионов профиля в `load_profile`) |
| `i8080_ci/headless_host.py` | `265544e0b1494a4380975dc8eaa8ed6cec24a8098e479c0128aacb53662f1cfa` | изменён (headless: тот же seeding `mem_data`) |
| `tests/test_quasi_disk.py` | `d4b3bc4f37b2a295503ac7df088cf416232f4b5e67e7c21b04bfbebf3ad427b5` | новый |
| `tests/test_cpm_boot.py` | `9dfdbf069b7e9d39e953fa4282cbc325d72a0d2c5244525fa743bfb6249e77a1` | изменён (34 проверки, образ из компонентов GitHub, VT-52) |
| `images/micro80_cpm.img` | `2bad24c82b66607af98d8645393c5266936387adf8dda896a35ee5056380a46c` | новый (образ в банках 0 и 1 из компонентов GitHub, СТАНД .COM исправлен; лицензия не проверена — локально) |
| `images/micro80_cpm_boot0.bin` | `9ef08374b17686a65da01ceffc35b51275969f7109efe4a5bef778484361d4d3` | новый (32-байтовый загрузчик в RAM) |
| `LICENSE-SUPPLEMENT.md` | `5db743317a3f7facccb9695c755a103cdac0d0d4d0bce1bac381e2ae4ae22844` | изменён (происхождение образа из компонентов GitHub) |
| `run_tests.py` | `fecfbca9125619e1e612364a0fbac8861b5373720aa65eb961cc6041e2c22285` | изменён (+test_cpm_boot) |
| `modules/memory/banked.py` | `3642c1c4949ca9f752fe4f0890bf2149c4fdc86a8a3fcf97c44330f5a77af059` | без изменений |
| `profiles/micro80.toml` | `c02700ca0c5abb0c4ba8619c1eb6aba850a6ce19210c13550bc2dea473ef57ff` | без изменений |

---

## 10. Загрузка CP/M — блокер снят найденным образом

Исходный блокер (нет CP/M-системного образа и носителя загрузки) **снят**: образы найдены.

**Где найдены:**
- **GitHub `prokushev/micro-80-cpm` @ 58eef422**: готовые бинарники `bin/` (ccp.bin 1913 Б,
  bdos.bin 3584 Б, bios.bin, loader.bin, term.bin), утилиты `com/` (BASIC.COM, ch.com,
  dump.com, power.com, romdisk.com, stat.com и др.), полные исходники `src/` (ccp, bdos,
  bios, romdisk, sysgen, pip, ed, dump… и пр.), host-инструменты `tools/` (ASM80, LINK,
  PLM80, bin2rk — **не запускались** по правилу задачи). Готового дискового образа в
  репозитории нет — `romdisk.rom` строится утилитами под работающей CP/M.
- **`c:\smallc` (read-only)**: артефакты проверки компилятора smallc — принятый базовый
  образ `boot64k.img` (`d526c71b…`, P1_CPM_EMPTY_BOOT/HEAD) и полный образ `markercpm.img`
  (`73343b3c…`, P1_CPM_SMALLC_COM/HEAD/build) с проверенным сценарием 9/9:
  «A> → DIR → MARKER → P1_SMALLC_COM_OK → DIR», finalPC=0DACE (CCP idle). Копии
  `bin/ccp.bin` (`497430be…`) и `bin/bdos.bin` (`9b15e719…`) — в
  `P1_CPM_EMPTY_BOOT/HAND-TOOLS/upstream/bin/`.

**Результат:** образ `images/micro80_cpm.img` **собран из компонентов** upstream
(`bin/ccp.bin`, `bin/bdos.bin`, `bin/bios.bin`, `bin/term.bin` + утилиты `com/`:
CH, DUMP, ROMDISK, PWRETOOL) по стандартной раскладке CP/M 2.2 и размещён в
**банках 0 и 1 квазидиска** (`quasi_disk file=` → `QuasiDisk.load_bank_file`). В RAM
загружается только 32-байтовый загрузчик `images/micro80_cpm_boot0.bin` (@0000), который
копирует банк 0 в основную карту через стековые циклы квазидиска и передаёт управление
BIOS образа. Загрузка проверена `tests/test_cpm_boot.py` (54/54): сброс → загрузчик
копирует банк → «A>» (VT-52) → ввод с клавиатуры → reset. CCP/BDOS не подменялись —
в образе настоящие CCP/BDOS/BIOS/TERM upstream rev 58eef422. Ревизия репозитория
проверена: HEAD main = `58eef42275a7a3beea98d4c4b96c431d0a8e63fc` (2025-09-23) —
последняя открытая ревизия, обновление не требуется.

**Исправление загрузки в GUI/headless («загружался монитор вместо CP/M»).** Корневая
причина: `I8080Emulator.reset()` безусловно выполнял `self.io_ports = {}`, уничтожая
`_IOPortsAdapter` (мост io_ports → шина, установленный `connect_cpu`); после reset
`OUT 40h` писался в обычный dict, а не в шину → маска квазидиска оставалась 0xFF →
стековые чтения загрузчика шли в пустую основную RAM → копия банка 0 писалась нулями,
CPU доходил до монитора (PC=0xFF4D). Исправления:

1. `i8080_emulator.py` — `reset()` сбрасывает `io_ports` только для автономного
   эмулятора (без шины): `if getattr(self, 'memory_bus', None) is None`.
2. `i8080_ci/main_window.py` и `i8080_ci/headless_host.py` — `load_profile` сеет
   `mem_data` из ВСЕХ регионов профиля (RAM с загрузчиком `file=` + ROM с монитором)
   ДО замены RAM-регионов на единый `RAMRegion(0x0000,0xFFFF,mem_data)`; иначе
   `set_pc_to_memory_start` ставил PC=min(mem_data)=F800 (монитор) вместо 0000.

Проверено: headless-загрузка PC=0000 → загрузчик → копия → CCP «A>»; GUI-логика
(HeadlessHost): PC=0000, mem_data=загрузчик+монитор, копия легла (C400=`C3 27`,
DA00=`C3 7E`, F500=`C3 49`). Baseline родного micro80 не затронут (baseline использует
set_pc+step без reset после connect_cpu).

**Остаются незакрытыми (не блокеры запуска CP/M):**
1. **Лицензия образа** — в корне ревизии 58eef422 нет файла LICENSE; образ используется
   только локально, в коммит не включался до проверки лицензии.
2. **Родной загрузчик от монитора** — носители `romdisk.rom` / образ ленты (`cas`) в
   проекте отсутствуют; путь «монитор → лента/ROM-диск → CP/M» зафиксирован в профиле как
   альтернативный, но не реализован (образ системы уже в RAM профиля — загрузчик не
   блокируется).

---

## 11. Регрессионные тесты

`run_tests.py`: **40 файлов OK, 1099 проверок, 0 провалов, 0 ошибок** (включая
`test_cpm_boot.py` 34 и `test_quasi_disk.py` 84, а также затронутые `test_banked.py` 7,
`test_memory_bus.py` 1, `test_system_integration.py` 63, `test_interrupts.py` 12,
`test_8085.py` 44). Отдельно `test_system_profiles.py` 55, `test_config.py` 50,
`test_system.py` 53 — все PASS. Baseline родного micro80 повторён после CP/M-правок
(`_baseline_check.py`, 17/17). Регрессий нет.

---

## 12. Ленточный интерфейс (магнитофон) — TapePort

Ленточный интерфейс (запись/чтение данных на магнитную ленту) добавлен в оба
профиля Микро-80 (`micro80`, `micro80_cpm`). Реализация — `modules/io/tape.py`
(`TapePort`, наследник `IODevice`).

**Аппаратная основа (эталон — оригинальная прошивка монитора, не изменялась).**
Дизассемблер `roms/micro80_monitor.bin` подтверждает побитовый протокол на порту 01H:
- `TapeReadByte` = F806 → FD95: `IN A,01H` — ожидание фронта, bit0 = данные, bit1 = тактовый фронт.
- `TapeWriteByte` = F80C → FDE6: `OUT 01H,A` — 2 фазы на бит (~бит, бит), порядок MSB-first.
- `inc/syscalls.inc`: TapeReadByte EQU 0F806H, TapeWriteByte EQU 0F80CH.

**Инверсия диапазона портов (аппаратная инверсия шины адреса Микро-80).**
Для устройства на N портов с базовым адресом B логический порт B+k отображается
в физический B+(N−1−k). Инверсия выполняется в **родительском** устройстве
(PPI, `port_invert = true`): карта `0x04↔0x07, 0x05↔0x06`. У ленты собственного
параметра инверсии **нет** — это один порт, для него инверсия тривиальна.

**Иерархия устройств (как у клавиатуры).** Лента — дочернее устройство PPI:
`connect_to_ppi(ppi)` устанавливает связь `tape._ppi → PPI`. Лента не закреплена
«напрямую к порту» (костыль), а относится к той же PPI-подсистеме ввода-вывода,
что и клавиатура (keyboard8x8). При этом лента владеет собственным портом 01H —
побитовый протокол не укладывается в 8-битные параллельные порты PPI A/B/C/Ctrl.

**Размещение в профиле.** `base_port = 0x01` (порт рутины монитора), `ppi_device = "PPI"`.
Карта портов: 0x01 — Tape; 0x04–0x07 — PPI (инверсия); 0x40 — QuasiDisk.

**Модель порта (TapePort).**
- `OUT 01H`: захват бита перфоратора; вторая фаза пары = бит данных → очередь считывателя (loopback).
- `IN 01H`: данные на bit0, тактовый фронт на bit1 (каждое чтение ≠ предыдущего).
- Протокол приёма (TapeReadByte, FD95): **17 чтений на байт** (1 sync-чтение + 8 итераций × (edge-wait + post-delay)). Ячейка данных продвигается по формуле `idx = 8*(чтение//17) + (чтение%17)//2` — ровно 8 бит на байт; sync-чтение показывает текущую ячейку, не потребляя бит (устранён полубитовый дрейф окна приёма).
- `decode_punch()`: декодирование захваченного потока в байты (MSB-first).
- `feed_bytes(data)`: подача образа ленты в поток чтения (выгрузка файла на ленту).
- `capture_reader()`: чтение текущего потока считывателя как байты (MSB-first).
- `reset()`: очистка потоков (лента — переносимый носитель).

**Форматы ленты и виджет «магнитофон».**
`modules/io/tape_format.py` описывает представление файла на ленте для двух машин:
- **Микро-80** (`Micro80Format`): побитовый протокол монитора; образ = `[лидер 0x00×8][маркер E6][сумма lo/hi (16 бит)][длина lo/hi][имя файла?][данные]`. Контрольная сумма — 16-битная аддитивная (как в CH). Имя файла в поток по умолчанию не передаётся.
- **Радио-86РК** (`Radio86Format`): побайтовый формат; образ = `[длина lo/hi][имя файла?][данные][контрольная сумма]`. Основная особенность — **8-битная аддитивная контрольная сумма** байтов данных (modulo 256). Имя файла может передаваться в потоке.
Общие хелперы: `bytes_to_bits_msb`/`bits_to_bytes_msb` (MSB-first), `checksum8`/`checksum16`, `get_format(machine)`, `list_machines()`.

`ui/tape_widget.py` (`TapeWidget`) — виджет кассетного магнитофона: обмен между заданной папкой и ленточным устройством. Выбор типа микро-ЭВМ (Микро-80 / Радио-86РК) определяет формат; список файлов папки — для отправки на ленту; поле имени — для сохранения принятых данных (если имя не передаётся в потоке); флаг «Имя в потоке». Виджет открывается из `DeviceManagerDialog` для устройства `TapePort` (спец-случай в `ui/device_manager.py`). Техническая информация не выводится — только краткий статус.

**Статус:** ✅ PASS — тест чтения/записи (`_tape_rw_test.py`): регистрация, инверсия PPI, иерархия tape→PPI, запись (48 фаз), decode_punch (55aa3c), чтение (тактовый фронт [0,1,0,1]). Формальный тест `tests/test_tape_widget.py` (43 проверки): контрольные суммы, MSB-first, round-trip обоих форматов, ловля повреждения, работа виджета (offscreen) — все пройдены; добавлен в `run_tests.py`.

**Дальнейшие шаги (план):**
1. ~~Полный end-to-end тест CH (CHANGER wer. 1.3)~~ — протокол приёма/передачи подтверждён (передача round-trip, marker-sync E6→0x19); путь приёма исправлен (17 чтений/байт).
2. ~~Формальный тест~~ — выполнен `tests/test_tape_widget.py` (в run_tests.py).
3. При необходимости — документирование протокола в OPCODE_REFERENCE.md; добавление устройства ленты в профиль Радио-86РК (`profiles/radio86rk.toml` сейчас без tape).

## 13. Консолидация CP/M — единственная полная версия (2026-12-16)

По итогам анализа первоначальной компактной версии CP/M (4 программы: CH, DUMP,
ROMDISK, PWRETOOL — найдены ошибки и ограничения) проект консолидирован к
единственной **полной** версии (10 программ, ошибки устранены, ограничения сняты).

**Удалено (первоначальная компактная версия):**
- `images/micro80_cpm.img` (дубль полного образа после синхронизации 2026-12-16);
- `images/micro80_cpm_boot.img` (boot-only вариант, никем не использовался; при
  необходимости пересоздаётся `tools/build_boot_image.py`);
- `profiles/micro80_cpm.toml` (компактный профиль).

**Оставлено (единственная полная версия):**
- `images/micro80_cpm_full.img` — полная поставка CP/M 2.2 (10 программ: CH, DUMP,
  ROMDISK, PWRETOOL, STAT, PIP, ED, SUBMIT, LOAD, SYSGEN), SHA-256 2bad24c8…;
- `images/micro80_cpm_full.manifest.json` — provenance (layout, programs);
- `images/micro80_cpm_boot0.bin` — 32-байтовый RAM-загрузчик (регион @0000);
- `profiles/micro80_cpm_full.toml` — единственный CP/M-профиль (RAM 62 КиБ,
  Monitor ROM, PPI 0x04, keyboard8x8, discrete_video E800/E000, quasi_disk 8×64 КиБ
  порт 0x40, tape).

**Перевод тестов** (все зелёные после консолидации):
- `tests/test_cpm_boot.py` — `load_profile("micro80_cpm_full")` (67/67);
- `tests/test_quasi_disk.py` — секция 5 на `micro80_cpm_full` (84/84);
- `tests/test_cpm_dump_ch.py` — один профиль `micro80_cpm_full` (9/9);
- `tests/test_cpm_unknown_cmd.py` — `PROFILES = ["micro80_cpm_full"]` (6/6);
- `tests/test_cpm_full_image.py` (24/24), `tests/test_cpm_interactive.py` (8/8) —
  уже использовали полный профиль.

Секции 3–12 выше описывают историческое состояние (включая Compact-имена
`micro80_cpm`/`micro80_cpm_boot.img`); актуальное единственное состояние — здесь.

## 14. Полная сборка 512 КиБ (13 программ) + EK_ADR = E800 — синхронизация @25c98f1

После точки консолидации (@312dee0) источник развивал полный образ: b052fa1 —
«Полный образ CP/M 512 КиБ (8 банков × 64 КиБ): все 13 программ» (tools/build_full_image.py;
добавлены ASM, POWER, BASIC — в минимальной 64-КиБ сборке они не помещались);
3d933a7 — EK_ADR-фикс: системная переменная позиции курсора VT52 @F75A предзаполнена
E800 (LE: 00 E8) — статический образ согласован с документированной картой памяти
(ранее было 0000; работа не нарушалась — монитор ROM инициализировал её при первом
выводе символа); 25c98f1 — финал (Release/ 108 файлов, manifest.json 523 файла).

**Принято в проект:**
- `images/micro80_cpm_full.img` — байт-идентичная копия образа источника (524288 Б,
  sha256 4e1863cb630c9fd5…); воспроизводимость: `tools/build_full_image.py` на нашем
  корне воспроизводит тот же SHA (12/12 PASS, отчёт artifacts/coordinator/CPM_FULL_IMAGE/).
- Раскладка банков: 0 — RAM-образ (JP DA00 @0, CCP@C400, BDOS@CC00, BIOS@DA00,
  TERM@F500, EK_ADR@F75A=E800, каталог @1800 из 13 записей, данные 1..20 @2000..BFFF);
  1 — WBOOT (CCP@0000/BDOS@0800) + идентичный каталог + данные 1..28; 2-4 — данные
  29..42; 5-7 — резерв (нули). Геометрия: блок N → дорожка 6+2N, банк floor(t/64)+1,
  офсет (t mod 64)×0x400.
- `modules/io/quasi_disk.py` — `load_image_file()`: файл ≤ банка → банки 0+1 (классическая
  схема, обратно совместимо), крупнее → раскладка по всем банкам; `device_config` —
  предзагрузка через него.
- Manifest переписан (13 программ: размеры/RC/карты блоков; банки; геометрия); профиль
  `micro80_cpm_full.toml` — комментарии 13 программ / 512 КиБ / EK_ADR = E800.
- Тесты: test_cpm_boot 58/58 (FILES 13 программ, `check_wboot_bank()` банка 1, EK_ADR
  E800, свободный слот @19A0, DIR ждёт BASIC + стабилизация сканирования клавиатуры
  перед вводом DUMP), test_cpm_full_image 25/25 (банки 0-7), test_cpm_dump_ch 9/9,
  test_cpm_interactive 8/8, test_cpm_unknown_cmd 6/6, test_quasi_disk 84/84.
- `tools/` — `build_full_image.py` (новый) + 4 обновлённых инструмента источника
  (cpm_launch_test, cpm_update_smoke, integration_smoke_test, verify_audit_chain);
  пути адаптированы (`_ref_micro80`, CI = корень, `micro80_cpm_full.img/.toml`).
- Документация: LICENSE-SUPPLEMENT.md (§2, §5), NOTES.md (§14), CPM_REVIEW_CHECKLIST.md
  (замечание EK_ADR закрыто; статус полной сборки), docs/CPM_STATUS.md +
  docs/PROJECT_STATUS.md — из источника @25c98f1.

## 15. Квазидиск ровно 256 КиБ (4×64 КиБ) + отдельный RAM-образ 64 КиБ — конфигурация C1 (19 программ)

Задача (2026-12-18): привести образ квазидиска Микро-80 CP/M к требованиям — образ
квазидиска **РОВНО 262144 Б (4 банка × 64 КиБ), БЕЗ банка RAM-образа системы внутри**;
RAM-образ базовой CP/M — **отдельный артефакт** (65536 Б). Рабочий каталог — этот проект
(i8080-5 CI, ветка master); из c:\AI\CP_M взяты только рабочие образы/контент (ветка C1:
DDT/M80/L80/LIB80/F80/FORLIB), CP_M не изменялся.

**Два артефакта:**
- `images/micro80_cpm_full.img` — образ квазидиска, 262144 Б (4 файла-банка × 64 КиБ,
  дорожки 0–255, геометрия C1: dks=123, ofs=6, bls=2048). Файл-банк k = дорожки
  64k..64k+63: банк 0 — WBOOT CCP@0x0000 + BDOS@0x0800 (дорожки 0–5), каталог @0x1800
  (дорожки 6–7), данные блоков 1..28; банк 1 — данные 29..60; банк 2 — данные 61..92;
  банк 3 — свободный запас (нули). 92 блока данных = 184 КиБ ≤ 246 КиБ (dks=123).
  sha256 `496e7d2bdef3f18b…`; байт-воспроизводимо `tools/build_full_image.py` (19/19 PASS).
- `images/micro80_cpm_ram.img` — RAM-образ базовой CP/M, 65536 Б: вектор JP DA00@0,
  CCP@C400, BDOS@CC00, BIOS@DA00, TERM@F500, EK_ADR@F75A=E800, каталог @1800 (19 записей
  + 45×0xE5), данные блоков 1..20 @2000, ALV@DC07 (по блокам каталога — фикс краша ED)
  и DPB dks=123 @DB75. sha256 `98e163d4dd9956a2…`. Грузится напрямую в регион RAM
  профиля (file= / плоская загрузка PC=0); банк RAM-образа внутри квазидиска НЕ создан.

**Цепочка загрузки:** монитор ПЗУ (F800-FFFF; о квазидиске не знает — работает только
через PPI) → RAM-образ базовой CP/M грузится напрямую в регион RAM 0000-F7FF (профиль
`micro80_cpm_full.toml`: RAM-регион file=images/micro80_cpm_ram.img; плоская загрузка
8080-ci: первые 0xF800 байт в RAM, PC=0) → вектор JP DA00 → BIOS BOOT (sign-on
«*MikrO/80* CP/M 2.2») → SETUP → CCP «A>» → дальше квазидиском управляет сам BIOS
(SETTRK/READ/WRITE: DSKN → OUT 40h, ENDI0 → 0FFh). Старый 32-байтовый загрузчик
`images/micro80_cpm_boot0.bin` в новой схеме НЕ используется (legacy-артефакт).

**Маппинг банков (ключевое решение):** штатный BIOS SETTRK мапит дорожку t в маску
RLC^(1+floor(t/64)) от 0FE: дорожки 0–63→FD (драйвер-банк 1), 64–127→FB (банк 2),
128–191→F7 (банк 3), 192–255→EF (банк 4); драйвер-банк 0 / маска FE при 256 КиБ не
используется. Поэтому `quasi_disk.load_image_file()` изменён: файл-банк i → драйвер-банк
(i+1) % num_banks. Это правка прелоад-хелпера (наш код), а не ядра аппаратной модели
драйвера (8 банков × 64 КиБ, порт 40h, _bank_for_mask, стек-маршрутизация — не тронуты);
штатный BIOS/драйвер квазидиска не изменялись.

**Профиль** `profiles/micro80_cpm_full.toml`: RAM-регион 0000-F7FF file=
images/micro80_cpm_ram.img; quasi_disk (порт 40h) file=images/micro80_cpm_full.img;
проза под новую схему (два артефакта, раскладка банков, цепочка загрузки, 19 программ).

**Каталог (19 программ, конфигурация C1):** 13 базовых (CH/DUMP/ROMDISK/PWRETOOL/STAT/
PIP/ED/SUBMIT/LOAD/ASM/POWER/SYSGEN/BASIC) + DDT/M80/L80/LIB80/F80/FORLIB. Пакующая
аллокация от блока 1: CH[1], DUMP[2], ROMDISK[3], PWRETOOL[4], STAT[5-7], PIP[8-11],
ED[12-15], SUBMIT[16], LOAD[17], ASM[18-21], POWER[22-29], SYSGEN[30], BASIC[31-42],
DDT[43-45], M80[46-55], L80[56-61], LIB80[62-64], F80[65-78], FORLIB[79-92]. Блок N →
дорожка 6+2N; максимальная дорожка 190 < 256. Первый свободный слот каталога — 19
(@0x1A60 = 0xE5). Источники компонентов: _ref_micro80/github (prokushev/micro-80-cpm
rev 58eef422 + C1-бинарники cpm.z80.de / deramp.com).

**Тесты и инструменты:** test_cpm_full_image 30/30 (RAM-образ через шину + квазидиск
драйвер-банки 1–4; boot → «A>»; DIR — все 19 имён); test_cpm_boot 65/65 (каталог 19
программ, свободный слот @1A60, драйвер-банки, DUMP CH.COM «0000 C3 27 02», bus.reset());
test_cpm_dump_ch 9/9 (FULL_SET 19 имён, блок DUMP в драйвер-банке 1); test_cpm_interactive
8/8; test_cpm_unknown_cmd 6/6; test_quasi_disk 84/84. Инструменты: build_full_image 19/19
PASS (+ запись manifest); integration_smoke_test 14/14 PASS; build_boot_image 6/6 PASS
(перегенерирован boot-only вариант `images/micro80_cpm_boot.img`, sha `f081a2e8…`).
Полный шлюз run_tests.py: **48/48 файлов, 1395 проверок, 0 провалов**.

**Релиз (решение 2026-12-18):** в этом проекте нет Release//корневого manifest.json —
«релиз» = синхронизация `images/micro80_cpm_full.manifest.json` (перегенерируется сборщиком:
два артефакта, 4 банка, геометрия C1, 19 программ) + документация; образы потребляются
профилями/тестами напрямую из images/. Адаптация make_release.py из CP_M — возможный
следующий шаг (открытый пункт A3/A4 чек-листа).

## 16. Приёмка B3/B4/B5/B7 — 2026-12-20

Пункты чек-листа B3/B4/B5/B7 (CPM_REVIEW_CHECKLIST.md, раздел B) закрыты новым тестом
`tests/test_cpm_acceptance.py` (22 проверки, одна headless-сессия, QT offscreen + реальный
Keyboard8x8, профиль micro80_cpm_full):
- **B7** — статическая карта ядра до запуска (вектор JP DA00@0, CCP@C400=C3 27 C7,
  BDOS@CC00, BIOS@DA00=C3 7E DA, TERM@F500, монитор ROM@F800; WBOOT CCP@0 + BDOS@0x800
  в драйвер-банке 1 квазидиска) и после запуска: GOCPM перенаправляет вектор сброса на
  свой warm-boot вход (JP DA03@0 → DA36) — ядро не смещено.
- **B4** — FOOBAR → comerr «FOOBAR?» → новый промпт A> → DIR печатает каталог (19 имён C1).
- **B3** — DUMP CH.COM: hex-строки дампа на экране сверяются с байтами CH.COM в образе
  (драйвер-банк 1 @0x2000) и с исходным файлом — независимая сверка «образ vs дамп».
- **B5** — DUMP PIP.COM (7424 Б, блоки 8-11): чтение через границу блока 2048 Б (строки
  07F0/0800 непрерывны, == байтам образа на границе блоков 8/9); STAT → «A: R/W,
  SPACE: 60k» (30 свободных блоков × 2 КиБ; DPB хранит dks-1 = 122 — отсюда 60k).

Диагностика (при разработке): формат строк дампа — «ADDR XX XX ...» (адрес = смещение
файла, 16 Б/строка); каталог DIR печатается как «A: ИМЯ COM : ...» с выравниванием по 8+3;
ввод команд буферизуется монитором и обрабатывается после дорисовки предыдущего вывода.
Полный шлюз: 49/49 файлов, 1417 проверок, 0 провалов (run_tests.py: добавлен новый тест).

## 17. assemble8080: MACRO-80/TDL и форматы .obj (2026-12-21…22)

- Коммит 830e6ed — нативная поддержка MACRO-80 (M80) и TDL: EXTRN sym:type,
  CSEG/DSEG/BSEG, PAGE, .PABS/.PHEX/.I8080/.LADDR/.SALL, .OPSYN-алиасы, .DEFINE
  с [ ]-телами макросов (имена с % и $), скобочные IF/IFNOT/.IFE блоки, M80/TDL
  операторы в IF, промпты SYM =\, скобочные литералы [expr]/[CR]/[LF] в данных,
  DSW/DC/DCS; линковщик: COMFILE/trim (COM без fill-хвоста). Smoke на реальных
  источниках: SEDIT.MAC (0 ошибок, 1835 Б, 327 символов), 808macro+vedit-cp
  (0 ошибок, 71 warnings — межмодульные ссылки, норма для одно-модульной сборки).
- Коммит 5e2fb46 — dual-format .obj: JSON i8080-obj-v1 (канонический, 12 потребителей
  API не тронуты) + классический ASCII (Intel HEX-style: записи :LLTTAAAA<data><CC>,
  типы 00=данные, 01=EOF, 10=символ, 11=внешний). load_obj — автоопределение по
  первым байтам; потери классики: relocations/data_lines/case_sensitive/source.
- Коммит 3834d42 — OMF-80 lite (бинарный: [type 1B][len 2B LE][data][chk 1B];
  LEDATA A0/A1, PUBDEF 90/91, EXTDEF 8C, MODEND 8A/8B; неизвестные типы пропускаются)
  + поверхностный тест B1/B2/B6 (tests/test_cpm_surface.py, 16 проверок: каталог
  19 слотов C1 / 0xE5-хвост, EX@12/RC@15/map[16] для CH и PIP, сессия boot → CH →
  «CHANGER»). Полная приёмка CP/M передана внешнему проекту.
- Шлюз: 53/53 файлов, 1543 проверки, 0 провалов. Спецификации форматов —
  ASSEMBLER_GUIDE.md §7.2; планы — docs/superpowers/plans/2026-12-2[12]-*.md.
- Кандидат на будущее: байтовая сверка OMF-80 lite с реальным Intel M80/L80 .obj
  (при появлении образца; парсер терпим, спека задокументирована).
