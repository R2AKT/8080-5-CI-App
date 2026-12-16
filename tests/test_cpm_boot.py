"""
Тест загрузки CP/M в профиле micro80_cpm_full (Intel 8080, опкоды по OPCODE_REFERENCE.md).

СХЕМА (образ CP/M из компонентов GitHub НА КВАЗИДИСКЕ, загрузчик в RAM):
  Образ собран из компонентов prokushev/micro-80-cpm rev 58eef422 (bin/ccp.bin,
  bdos.bin, bios.bin, term.bin + утилиты com/ CH/DUMP/ROMDISK/PWRETOOL) и размещён
  в БАНКАХ 0 И 1 квазидиска (device_config.load_bank_file(0/1, file)). В RAM 0000-F7FF
  загружается только 32-байтовый загрузчик images/micro80_cpm_boot0.bin по адресу 0000
  (вектор сброса эмулятора PC=0000). Загрузчик выбирает банк 0 (OUT 40h,0FEh), копирует
  банк 0020-F7FF в основную RAM через стековые циклы (POP читает банк, MOV пишет основную
  карту), выключает перенаправление (OUT 40h,0FFh) и передаёт управление BIOS (JMP DA00).

  Раскладка образа (CP/M 2.2, 65536 Б): 0000 — вектор C3 00 DA (JP DA00); C400 — CCP;
  CC00 — BDOS (6x00 + JMP CC11); DA00 — таблица BIOS (15xJP + MVI A,FF; RET: BOOT DA7E,
  WBOOT DA36); F500 — TERM; F75A — EK_ADR = E800 (позиция курсора VT52); каталог @1800 (13 программ); данные @2000; 8 банков × 64 КиБ
  (дорожка 8+). Геометрия DISKDEF (Micro-80): diskdef 0,1,8,1,2048,229,64,32,6
  (bls=2048, ofs=6 системных дорожек, dir=64, cks=32).

  Точки входа CP/M (настраивает BIOS-рутина GOCPM при загрузке): 0000 = WARM BOOT
  (JMP WBOOT, повторный вход в CP/M); 0005 = ВХОД BDOS (JMP BDOS, вызов сервисов с
  номером функции в регистре C). Программа-.COM штатно выходит либо RET (возврат в CCP,
  вызвавшего её через CALL 0100), либо JMP 0000 (warm boot).

  СТАНД .COM-программ (CH/DUMP/ROMDISK): 0100: EB 40 EB C3 lo hi (XCHG; MOV B,B; XCHG;
  JMP <адрес сетав-а релокатора>), затем DOS-строка «This CP/M-80 program can't be
  executed under MS-DOS.» + CR LF + '$', код программы, РЕЛОКАТОР (LXI H,src / LXI D,dst /
  LXI B,count), цикл копии (7E 12 23 13 0B 78 B1 C2 loop) и JMP 0100. ВАЖНО: JMP должен
  указывать на сетав-а релокатора (3 LXI-инструкции), а не прямо в цикл копии — иначе копия
  исполняется с произвольными регистрами CCP (runaway copy). В файлах .COM это исправлено
  (цель JMP = адрес сетав-а = адрес цикла копии минус 9 байт).

  Консоль образа — VT-52 (term.bin @F500): вывод в видеопамять E800+ через системную
  переменную EK_ADR (@F75A = E800 — предзаполненная позиция курсора VT52); ввод через точки входа МОНИТОРа (InputSymbol F803,
  GetKeyboardStatus F812) + клавиатура 8×8 на 8255. DIR — встроенная intrinsic-команда CCP
  (не отдельная DIR.COM): печатает каталог строкой «A: » + записи (name.ljust(9)+ext,
  разделитель « : », 4 записи/строку).

  При запуске «DUMP CH.COM» CCP кладёт КОМАНДНЫЙ ХВОСТ «CH.COM» в FCB@005C (fcb equ 005Ch),
  поэтому DUMP дампит CH.COM (не DUMP.COM). DUMP НЕ ожидает команду/клавишу после вывода —
  он восстанавливает SP и выходит RET в CCP.

Профиль загружается штатно (ComputerSystem.load_profile).

Проверяется:
  1. Профиль и образ: RAM-регион с file=загрузчика; загрузчик в RAM 0000; образ в БАНКАХ 0
     И 1 квазидиска (вектор JP DA00 / CCP / BDOS / таблица BIOS с VT-52 и точками монитора /
     TERM / EK_ADR / каталог @1800 с RC и ALV); монитор ПЗУ цел; квазидиск и клавиатура
     зарегистрированы; маршрутизация стека включена; маска по умолчанию FF.
  2. Загрузка: PC=0000 → загрузчик копирует банк 0 → RAM → «A>» в видеопамяти; после
     загрузки RAM содержит копию образа (CCP/BIOS/TERM), банки 0 и 1 не изменены, маска FF.
  3. Сценарий от «A>»: DIR (каталог одной строкой) и DUMP CH.COM (hex-дамп запатченного CH,
     первая строка 0000 EB 40 EB C3 88 04), затем штатный возврат к новому «A>» (ввод
     нажатиями клавиш keyboard8x8, Enter = (7,4)).
  4. Целостность: bus.reset() восстанавливает загрузчик и pre-boot RAM; образ в банках 0
     и 1 и монитор ПЗУ сохраняются (QuasiDisk.reset банки не очищает).

Запуск: python tests/test_cpm_boot.py
"""
import os
import sys

# Устойчивый UTF-8 вывод при автономном запуске (✅/❌ не в cp1251).
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# QApplication нужен для сигналов QObject (headless, offscreen).
try:
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
except Exception:
    _app = None

from modules.system import ComputerSystem
from i8080_emulator import I8080Emulator

# Видеопамять символов VT-52 (в составе общей RAM 0000-F7FF, см. профиль micro80_cpm_full).
VIDEO_BASE, VIDEO_SIZE = 0xE800, 2048   # 64 столбца × 32 строки

CHUNK = 20000          # шагов за один вызов emu.run()
BOOT_CAP = 450000      # предел шагов до приглашения "A>" (копия ~285k + CCP)
DIR_CAP = 400000       # предел шагов на DIR (каталог)
DUMP_CAP = 1500000     # предел шагов на DUMP CH.COM (hex-дамп + возврат)

# Файлы на диске (полный образ — поставка 13 программ): (имя, расширение,
# RC=число записей по 128 Б, первый блок карты). Источник: c:\AI\CP_M @25c98f1.
FILES = [("CH", "COM", 7, 1), ("DUMP", "COM", 3, 2),
         ("ROMDISK", "COM", 1, 3), ("PWRETOOL", "COM", 14, 4),
         ("STAT", "COM", 40, 5), ("PIP", "COM", 58, 8), ("ED", "COM", 52, 12),
         ("SUBMIT", "COM", 11, 16), ("LOAD", "COM", 14, 17),
         ("ASM", "COM", 64, 18), ("POWER", "COM", 116, 22),
         ("SYSGEN", "COM", 8, 30), ("BASIC", "COM", 190, 31)]

passed = 0
failed = 0


def check(name, actual, expected):
    global passed, failed
    if actual == expected:
        print(f"  \u2705 {name}")
        passed += 1
    else:
        print(f"  \u274c {name}: ожидалось {expected!r}, получено {actual!r}")
        failed += 1


def section(title):
    print("\n" + "=" * 60)
    print(title)
    print("-" * 60)


def make_system():
    """Штатная загрузка профиля + подключение CPU."""
    system = ComputerSystem()
    system.load_profile("micro80_cpm_full")
    emu = I8080Emulator({})
    system.connect_cpu(emu)
    return system, emu


def video_text(bus):
    """Содержимое видеопамяти символов VT-52 (E800-EFFF) как bytes."""
    return bytes(bus.read((VIDEO_BASE + i) & 0xFFFF) for i in range(VIDEO_SIZE))


def run_until(bus, emu, done, cap):
    """Крутить чанками, пока done(видео) или предел шагов."""
    steps = 0
    while steps < cap:
        emu.run(CHUNK)
        steps += CHUNK
        if done(video_text(bus)):
            break
    return video_text(bus), steps


def run_to_stable(bus, emu, cap, stable_n=5):
    """Крутить чанками, пока видео не перестанет меняться на stable_n чанков."""
    steps = 0
    prev = video_text(bus)
    stable = 0
    while steps < cap:
        emu.run(CHUNK)
        steps += CHUNK
        v = video_text(bus)
        if v == prev:
            stable += 1
        else:
            stable = 0
        prev = v
        if stable >= stable_n:
            break
    return prev, steps


def type_key(kb, row, col, emu, hold=400):
    """Нажать клавишу (row,col), дать монитору отсканировать, отпустить."""
    kb.press_key(row, col)
    emu.run(hold)
    kb.release_key(row, col)
    emu.run(hold)


def type_string(kb, s, emu):
    """Напечатать строку s по раскладке keyboard8x8 (Micro-80, layouts/micro80.json)."""
    # Обратная таблица: символ (набор 1, без Shift) → (row, col). Enter='\r'→(7,4).
    rev = {}
    for (r, c), (a, b) in kb.keymap.items():
        rev.setdefault(a, (r, c))
        rev.setdefault(b, (r, c))
    for ch in s:
        if ch in rev:
            r, c = rev[ch]
            type_key(kb, r, c, emu)


def check_image_bank(qd, bank):
    """Проверить раскладку образа CP/M в указанном банке квазидиска."""
    b = f"банк {bank}"
    check(f"{b}: вектор сброса JP DA00",
          [qd.read_bank(bank, i) for i in range(3)], [0xC3, 0x00, 0xDA])
    check(f"{b}: CCP @C400 (JMP C727)",
          [qd.read_bank(bank, 0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
    check(f"{b}: BDOS @CC00 (6x00 + JMP CC11)",
          [qd.read_bank(bank, 0xCC00 + i) for i in range(8)],
          [0, 0, 0, 0, 0, 0, 0xC3, 0x11])
    check(f"{b}: BIOS @DA00 (вектор JP DA7E)",
          [qd.read_bank(bank, 0xDA00 + i) for i in range(3)], [0xC3, 0x7E, 0xDA])
    check(f"{b}: VT-52 консоль в таблице BIOS (CONST/CONIN/CONOUT → F5xx)",
          [qd.read_bank(bank, 0xDA06 + i) for i in range(3)] +
          [qd.read_bank(bank, 0xDA09 + i) for i in range(3)] +
          [qd.read_bank(bank, 0xDA0C + i) for i in range(3)],
          [0xC3, 0x06, 0xF5, 0xC3, 0x03, 0xF5, 0xC3, 0x00, 0xF5])
    check(f"{b}: точки монитора в таблице BIOS (List/TapeW/TapeR → F8xx)",
          [qd.read_bank(bank, 0xDA0F + i) for i in range(3)] +
          [qd.read_bank(bank, 0xDA12 + i) for i in range(3)] +
          [qd.read_bank(bank, 0xDA15 + i) for i in range(3)],
          [0xC3, 0x0F, 0xF8, 0xC3, 0x0C, 0xF8, 0xC3, 0x06, 0xF8])
    check(f"{b}: TERM @F500 (JP F549)",
          [qd.read_bank(bank, 0xF500 + i) for i in range(3)], [0xC3, 0x49, 0xF5])
    # EK_ADR @F75A = E800: системная переменная позиции курсора VT52-терминала
    # предзаполнена в образе (монитор ROM инициализирует её при первом выводе).
    check(f"{b}: EK_ADR @F75A = E800 (позиция курсора VT52)",
          [qd.read_bank(bank, 0xF75A + i) for i in range(2)], [0x00, 0xE8])
    # Каталог @1800: записи по 32 Б (статус@0=0x00, FN[1:9], FT[9:12], EX@12=0,
    # RC@15, первый блок карты@16). rec[13] — поле сборки (подсказка размера), не проверяется.
    for idx, (name, ext, rc, blk) in enumerate(FILES):
        rec = 0x1800 + idx * 32
        entry = bytes(qd.read_bank(bank, rec + i) for i in range(17))
        check(f"{b}: каталог @{rec:04X} '{name.ljust(8)}{ext.ljust(3)}' EX=0 RC={rc} map0={blk}",
              [entry[0], entry[1:9], entry[9:12], entry[12], entry[14], entry[15], entry[16]],
              [0x00, name.ljust(8).encode(), ext.ljust(3).encode(), 0x00, 0x00, rc, blk])
    check(f"{b}: свободная запись каталога @19A0 (слот 13) = 0xE5",
          qd.read_bank(bank, 0x19A0), 0xE5)


def check_wboot_bank(qd):
    """Проверить банк 1 — дисковый WBOOT-регион полного образа (512 КиБ).

    Банк 1 не является RAM-образом: в нём CCP @0000 и BDOS @0800 (источник WBOOT),
    каталог идентичен банку 0, данные блоков — по дисковой геометрии
    (блок N -> дорожка 6+2N, банк floor(t/64)+1, офсет (t mod 64)×0x400).
    """
    check("банк 1: WBOOT-регион CCP @0000 (JMP C727)",
          [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
    check("банк 1: WBOOT-регион BDOS @0800 (6x00 + JMP CC11)",
          [qd.read_bank(1, 0x0800 + i) for i in range(8)],
          [0, 0, 0, 0, 0, 0, 0xC3, 0x11])
    entry = bytes(qd.read_bank(1, 0x1800 + i) for i in range(17))
    check("банк 1: каталог @1800 идентичен банку 0 (CH COM EX=0 RC=7 map0=1)",
          [entry[0], entry[1:9], entry[9:12], entry[12], entry[14], entry[15], entry[16]],
          [0x00, b"CH      ", b"COM", 0x00, 0x00, 7, 1])
    check("банк 1: свободная запись каталога @19A0 (слот 13) = 0xE5",
          qd.read_bank(1, 0x19A0), 0xE5)
    check("банк 1: блоки данных @2000 не нули",
          any(qd.read_bank(1, 0x2000 + i) for i in range(64)), True)
    check("банк 2: блоки данных @2000 не нули (блоки 29-42)",
          any(qd.read_bank(2, 0x2000 + i) for i in range(64)), True)
    check("банки 3-7: резерв/запас (нули)",
          all(qd.read_bank(b, a) == 0 for b in (3, 4, 5, 6, 7)
              for a in (0x0000, 0x2000, 0xF75A)), True)


# =====================================================================
section("1. Профиль, загрузчик в RAM и образ на квазидиске (8 банков × 64 КиБ)")
# =====================================================================
system, emu = make_system()
bus = system.bus
qd = system.devices["QuasiDisk"]
kb = system.devices["Keyboard"]

ram = next(r for r in bus.memory_regions
           if getattr(r, "start", None) == 0x0000 and getattr(r, "end", None) == 0xF7FF)
check("RAM-регион 0000-F7FF", (ram.start, ram.end), (0x0000, 0xF7FF))
check("загрузчик в RAM @0000 (MVI A,FE; OUT 40)",
      [bus.read(i) for i in range(4)], [0x3E, 0xFE, 0xD3, 0x40])
check_image_bank(qd, 0)
check_wboot_bank(qd)
check("монитор ПЗУ не тронут @F800 (C3 1B F8)",
      [bus.read(0xF800 + i) for i in range(3)], [0xC3, 0x1B, 0xF8])
check("RAM C400 до загрузки пуста (образ ещё не скопирован)", bus.read(0xC400), 0x00)
check("квазидиск в профиле", "QuasiDisk" in system.devices, True)
check("клавиатура в профиле", "Keyboard" in system.devices, True)
check("маршрутизация стековых циклов включена", bus.stack_cycle_routing_enabled, True)
check("маска квазидиска по умолчанию FF", bus.io_read(0x40), 0xFF)

# =====================================================================
section("2. Загрузка CP/M с квазидиска до приглашения A> (видео VT-52)")
# =====================================================================
emu.set_pc(0x0000)  # штатный вектор сброса: загрузчик в RAM
vid, steps = run_until(bus, emu, lambda v: b"A>" in v, BOOT_CAP)
check("загрузка достигла приглашения A> в видеопамяти", b"A>" in vid, True)
check("загрузка в пределах шагов", steps < BOOT_CAP, True)
print(f"     [boot: шагов={steps}]")
check("после загрузки RAM C400 = копия CCP (C3 27 C7)",
      [bus.read(0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("после загрузки RAM DA00 = копия BIOS (C3 7E DA)",
      [bus.read(0xDA00 + i) for i in range(3)], [0xC3, 0x7E, 0xDA])
check("после загрузки RAM F500 = копия TERM (C3 49 F5)",
      [bus.read(0xF500 + i) for i in range(3)], [0xC3, 0x49, 0xF5])
check("банк 0 квазидиска не изменён загрузчиком (CCP @C400)",
      [qd.read_bank(0, 0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("банк 1 квазидиска не изменён загрузчиком (каталог CH @1800)",
      [qd.read_bank(1, 0x1800 + i) for i in range(9)], [0x00] + [ord(c) for c in "CH      "])
check("маска квазидиска возвращена в FF загрузчиком", bus.io_read(0x40), 0xFF)

# =====================================================================
section("3. Сценарий от A>: DIR (каталог) и DUMP CH.COM (hex-дамп + возврат)")
# =====================================================================
# --- DIR: встроенная intrinsic-команда CCP печатает каталог (полный образ — 13 программ) ---
type_string(kb, "DIR", emu)
type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
# Ждём появления последней программы каталога (BASIC, слот 12) — DIR напечатан полностью.
expected_names = [n for n, _, _, _ in FILES]
vid, steps = run_until(bus, emu, lambda v: b"BASIC" in v, DIR_CAP)
check("DIR напечатал каталог (все имена из FILES в выводе)",
      all(n.encode() in vid for n in expected_names), True)
check("DIR напечатал каталог (не менее 13 меток .COM)",
      vid.count(b"COM") >= len(FILES), True)
print(f"     [DIR: шагов={steps}]")

# --- DUMP CH.COM: hex-дамп CH полного образа (JP 0227; «CHANGER wer. 1.3») ---
# Стабилизация после DIR: сканирование клавиатуры перед вводом команды
emu.run(5000)

type_string(kb, "DUMP CH.COM", emu)
type_key(kb, 7, 4, emu)  # Enter
vid, steps = run_until(bus, emu, lambda v: b"0000 C3 27 02" in v, DUMP_CAP)
check("DUMP CH.COM: первая строка дампа = CH нового образа (C3 27 02 = JP 0227)",
      b"0000 C3 27 02" in vid, True)
print(f"     [DUMP начало: шагов={steps}]")
vid2, steps2 = run_to_stable(bus, emu, DUMP_CAP)
check("DUMP CH.COM: штатный возврат к приглашению A> (RET в CCP, не зависание)",
      b"A>" in vid2, True)
print(f"     [DUMP завершён: шагов={steps2}]")

# =====================================================================
section("4. Целостность системы и bus.reset()")
# =====================================================================
check("маска квазидиска не изменилась за сценарием", bus.io_read(0x40), 0xFF)
check("банк 0 по-прежнему содержит образ (CCP @C400)",
      [qd.read_bank(0, 0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("банк 1 по-прежнему содержит WBOOT-регион (CCP @0000)",
      [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("монитор ПЗУ по-прежнему цел @F800", bus.read(0xF800), 0xC3)

# bus.reset(): RAM-регион восстанавливает загрузчик из initial_data (pre-boot state),
# квазидиск сохраняет образ в банках (QuasiDisk.reset банки не очищает, маска → FF).
bus.reset()
check("bus.reset(): загрузчик восстановлен @0000",
      [bus.read(i) for i in range(4)], [0x3E, 0xFE, 0xD3, 0x40])
check("bus.reset(): RAM C400 снова пуста (pre-boot)", bus.read(0xC400), 0x00)
check("bus.reset(): образ в банке 0 квазидиска сохранён (C400)",
      [qd.read_bank(0, 0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("bus.reset(): банк 1 квазидиска — WBOOT-регион сохранён (CCP @0000)",
      [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("bus.reset(): маска квазидиска FF", bus.io_read(0x40), 0xFF)

# =====================================================================
print("\n" + "=" * 60)
print(f"ИТОГ: {passed}/{passed + failed} проверок пройдено")
print("=" * 60)
sys.exit(1 if failed else 0)