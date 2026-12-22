"""
Тест загрузки CP/M в профиле micro80_cpm_full (Intel 8080, опкоды по OPCODE_REFERENCE.md).

СХЕМА 2026-12-18 (квазидиск РОВНО 256 КиБ + отдельный RAM-образ):
  Образ квазидиска собран из компонентов prokushev/micro-80-cpm rev 58eef422 и C1-ветки
  (bin/ccp.bin, bdos.bin, bios.bin, term.bin + com/: CH/DUMP/ROMDISK/PWRETOOL/STAT/PIP/ED/
  SUBMIT/LOAD/ASM/POWER/SYSGEN/BASIC + DDT/M80/L80/LIB80/F80/FORLIB) и разложен по
  ФАЙЛ-банкам образа квазидиска (4 × 64 КиБ, дорожки 0-255, геометрия C1: dks=123, ofs=6,
  bls=2048). Загрузчик quasi_disk.load_image_file раскладывает файл-банки 0-3 в
  ДРАЙВЕР-банки 1-4 квазидиска: штатный BIOS SETTRK мапит дорожку t в маску
  RLC^(1+floor(t/64)) от 0FE — дорожки 0-63→FD (драйвер-банк 1), 64-127→FB (банк 2),
  128-191→F7 (банк 3), 192-255→EF (банк 4); драйвер-банк 0 / маска FE при 256 КиБ
  не используется.

  RAM-образ базовой CP/M — ОТДЕЛЬНЫЙ артефакт images/micro80_cpm_ram.img (65536 Б):
  0000 — вектор C3 00 DA (JP DA00); C400 — CCP; CC00 — BDOS (6x00 + JMP CC11);
  DA00 — таблица BIOS (BOOT DA7E, WBOOT DA36; консоль VT-52 → F5xx, точки монитора → F8xx);
  F500 — TERM; F75A — EK_ADR = E800 (позиция курсора VT52); каталог @1800 (19 программ);
  данные блоков 1..20 @2000; ALV @DC07 (по блокам каталога) и DPB dks=123 @DB75.
  RAM-образ грузится НЕПосредственно в регион RAM профиля (file= images/micro80_cpm_ram.img):
  плоская загрузка 8080-ci — PC=0000 → JP DA00 → BIOS BOOT (sign-on) → SETUP → CCP «A>».
  Загрузчик micro80_cpm_boot0.bin в этой схеме НЕ используется (legacy-артефакт).

  Точки входа CP/M: 0000 = WARM BOOT (JMP WBOOT); 0005 = ВХОД BDOS (JMP BDOS).
  Программа-.COM выходит либо RET (в CCP, вызвавшего через CALL 0100), либо JMP 0000.

  Консоль образа — VT-52 (term.bin @F500): вывод в видеопамять E800+ через EK_ADR
  (@F75A = E800); ввод через точки входа МОНИТОРа (InputSymbol F803, GetKeyboardStatus
  F812) + клавиатура 8×8 на 8255. DIR — встроенная intrinsic-команда CCP (печатает
  каталог: name.ljust(9)+ext, разделитель « : », 4 записи/строку).

  При запуске «DUMP CH.COM» CCP кладёт командный хвост «CH.COM» в FCB@005C, поэтому
  DUMP дампит CH.COM (не DUMP.COM); DUMP не ожидает клавишу — восстанавливает SP и RET.

Профиль загружается штатно (ComputerSystem.load_profile).

Проверяется:
  1. Профиль и образы: RAM-регион 0000-F7FF с RAM-образом (вектор JP DA00, система,
     таблица BIOS с VT-52 и точками монитора, TERM, EK_ADR, ALV/DPB, каталог @1800 с
     RC/картой блоков всех 19 программ, свободный слот @1A60 = 0xE5); монитор ПЗУ цел;
     квазидиск в драйвер-банках 1-4 (банк 1: WBOOT CCP+BDOS, каталог, данные 1-28;
     банки 2-3: данные 29-92; банк 4: нули); клавиатура; маршрутизация стека; маска FF.
  2. Загрузка: PC=0000 → RAM-образ → «A>» в видеопамяти; система в RAM ЦЕЛА (образ
     предзагружен, не «копия»); образ квазидиска не изменён; маска FF.
  3. Сценарий от «A>»: DIR (каталог 19 программ одной строкой) и DUMP CH.COM (hex-дамп,
     первая строка 0000 C3 27 02), затем штатный возврат к новому «A>» (ввод нажатиями
     клавиш keyboard8x8, Enter = (7,4)).
  4. Целостность: bus.reset() восстанавливает RAM-образ из initial_data (вектор, CCP);
     образ квазидиска в драйвер-банках сохранён (QuasiDisk.reset банки не очищает).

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
BOOT_CAP = 450000      # предел шагов до приглашения "A>" (RAM-образ грузится напрямую)
DIR_CAP = 400000       # предел шагов на DIR (каталог)
DUMP_CAP = 1500000     # предел шагов на DUMP CH.COM (hex-дамп + возврат)

# Файлы на диске (полный образ — поставка 19 программ, конфигурация C1): (имя,
# расширение, RC=число записей по 128 Б, первый блок карты). Блок N → дорожка 6+2N.
FILES = [("CH", "COM", 7, 1), ("DUMP", "COM", 3, 2),
         ("ROMDISK", "COM", 1, 3), ("PWRETOOL", "COM", 14, 4),
         ("STAT", "COM", 40, 5), ("PIP", "COM", 58, 8), ("ED", "COM", 52, 12),
         ("SUBMIT", "COM", 11, 16), ("LOAD", "COM", 14, 17),
         ("ASM", "COM", 64, 18), ("POWER", "COM", 116, 22),
         ("SYSGEN", "COM", 8, 30), ("BASIC", "COM", 190, 31),
         ("DDT", "COM", 38, 43), ("M80", "COM", 157, 46),
         ("L80", "COM", 84, 56), ("LIB80", "COM", 37, 62),
         ("F80", "COM", 213, 65), ("FORLIB", "REL", 209, 79)]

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


def check_ram_image(bus):
    """Проверить RAM-образ CP/M (отдельный артефакт, грузится в регион RAM профиля)."""
    check("RAM-образ: вектор сброса JP DA00",
          [bus.read(i) for i in range(3)], [0xC3, 0x00, 0xDA])
    check("RAM-образ: CCP @C400 (JMP C727)",
          [bus.read(0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
    check("RAM-образ: BDOS @CC00 (6x00 + JMP CC11)",
          [bus.read(0xCC00 + i) for i in range(8)],
          [0, 0, 0, 0, 0, 0, 0xC3, 0x11])
    check("RAM-образ: BIOS @DA00 (вектор JP DA7E)",
          [bus.read(0xDA00 + i) for i in range(3)], [0xC3, 0x7E, 0xDA])
    check("RAM-образ: VT-52 консоль в таблице BIOS (CONST/CONIN/CONOUT → F5xx)",
          [bus.read(0xDA06 + i) for i in range(3)] +
          [bus.read(0xDA09 + i) for i in range(3)] +
          [bus.read(0xDA0C + i) for i in range(3)],
          [0xC3, 0x06, 0xF5, 0xC3, 0x03, 0xF5, 0xC3, 0x00, 0xF5])
    check("RAM-образ: точки монитора в таблице BIOS (List/TapeW/TapeR → F8xx)",
          [bus.read(0xDA0F + i) for i in range(3)] +
          [bus.read(0xDA12 + i) for i in range(3)] +
          [bus.read(0xDA15 + i) for i in range(3)],
          [0xC3, 0x0F, 0xF8, 0xC3, 0x0C, 0xF8, 0xC3, 0x06, 0xF8])
    check("RAM-образ: TERM @F500 (JP F549)",
          [bus.read(0xF500 + i) for i in range(3)], [0xC3, 0x49, 0xF5])
    # EK_ADR @F75A = E800: системная переменная позиции курсора VT52-терминала
    # предзаполнена в образе (монитор ROM инициализирует её при первом выводе).
    check("RAM-образ: EK_ADR @F75A = E800 (позиция курсора VT52)",
          [bus.read(0xF75A + i) for i in range(2)], [0x00, 0xE8])
    # ALV/DPB — фикс краша ED и геометрия C1 (dks=123).
    check("RAM-образ: ALV @DC07 != все 0xFF (корень краша ED устранён)",
          any(bus.read(0xDC07 + i) != 0xFF for i in range(16)), True)
    check("RAM-образ: DPB dks=123 (dks-1=0x7A @DB75-76)",
          [bus.read(0xDB75), bus.read(0xDB76)], [0x7A, 0x00])
    # Каталог @1800: записи по 32 Б (статус@0=0x00, FN[1:9], FT[9:12], EX@12=0,
    # RC@15, первый блок карты@16). rec[13] — поле сборки (подсказка размера), не проверяется.
    for idx, (name, ext, rc, blk) in enumerate(FILES):
        rec = 0x1800 + idx * 32
        entry = bytes(bus.read(rec + i) for i in range(17))
        check(f"каталог @{rec:04X} '{name.ljust(8)}{ext.ljust(3)}' EX=0 RC={rc} map0={blk}",
              [entry[0], entry[1:9], entry[9:12], entry[12], entry[14], entry[15], entry[16]],
              [0x00, name.ljust(8).encode(), ext.ljust(3).encode(), 0x00, 0x00, rc, blk])
    # Свободные слоты каталога: 19 программ → первый свободный слот 19 @0x1A60.
    check("каталог: свободная запись @1A60 (слот 19) = 0xE5",
          bus.read(0x1A60), 0xE5)


def check_driver_banks(qd):
    """Проверить драйвер-банки квазидиска 1-4 (файл-банк i → драйвер-банк i+1).

    Драйвер-банк 1 (дорожки 0-63): WBOOT-регион CCP @0000 + BDOS @0800 (дорожки 0-5),
    каталог @1800 (идентичен RAM-образу), данные блоков 1..28 (блок N → t=6+2N,
    офсет (t mod 64)×0x400). Драйвер-банки 2-3: данные блоков 29..60 и 61..92.
    Драйвер-банк 4 (дорожки 192-255): свободный запас (нули).
    """
    check("драйвер-банк 1: WBOOT-регион CCP @0000 (JMP C727)",
          [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
    check("драйвер-банк 1: WBOOT-регион BDOS @0800 (6x00 + JMP CC11)",
          [qd.read_bank(1, 0x0800 + i) for i in range(8)],
          [0, 0, 0, 0, 0, 0, 0xC3, 0x11])
    entry = bytes(qd.read_bank(1, 0x1800 + i) for i in range(17))
    check("драйвер-банк 1: каталог @1800 идентичен RAM-образу (CH COM EX=0 RC=7 map0=1)",
          [entry[0], entry[1:9], entry[9:12], entry[12], entry[14], entry[15], entry[16]],
          [0x00, b"CH      ", b"COM", 0x00, 0x00, 7, 1])
    check("драйвер-банк 1: свободная запись каталога @1A60 (слот 19) = 0xE5",
          qd.read_bank(1, 0x1A60), 0xE5)
    check("драйвер-банк 1: блоки данных 1..28 @2000 не нули",
          any(qd.read_bank(1, 0x2000 + i) for i in range(64)), True)
    check("драйвер-банк 2: блоки данных 29..60 @0000 не нули",
          any(qd.read_bank(2, 0x0000 + i) for i in range(64)), True)
    check("драйвер-банк 3: блоки данных 61..92 @0000 не нули",
          any(qd.read_bank(3, 0x0000 + i) for i in range(64)), True)
    check("драйвер-банк 4: свободный запас (нули)",
          all(qd.read_bank(4, a) == 0 for a in (0x0000, 0x2000, 0xF800)), True)


# =====================================================================
section("1. Профиль, RAM-образ и образ квазидиска 256 КиБ (драйвер-банки 1-4)")
# =====================================================================
system, emu = make_system()
bus = system.bus
qd = system.devices["QuasiDisk"]
kb = system.devices["Keyboard"]

ram = next(r for r in bus.memory_regions
           if getattr(r, "start", None) == 0x0000 and getattr(r, "end", None) == 0xF7FF)
check("RAM-регион 0000-F7FF", (ram.start, ram.end), (0x0000, 0xF7FF))
check_ram_image(bus)
check("монитор ПЗУ не тронут @F800 (C3 1B F8)",
      [bus.read(0xF800 + i) for i in range(3)], [0xC3, 0x1B, 0xF8])
check_driver_banks(qd)
check("квазидиск в профиле", "QuasiDisk" in system.devices, True)
check("клавиатура в профиле", "Keyboard" in system.devices, True)
check("маршрутизация стековых циклов включена", bus.stack_cycle_routing_enabled, True)
check("маска квазидиска по умолчанию FF", bus.io_read(0x40), 0xFF)

# =====================================================================
section("2. Загрузка CP/M из RAM-образа до приглашения A> (видео VT-52)")
# =====================================================================
emu.set_pc(0x0000)  # штатный вектор сброса: RAM-образ @0000 (JP DA00 → BIOS BOOT)
vid, steps = run_until(bus, emu, lambda v: b"A>" in v, BOOT_CAP)
check("загрузка достигла приглашения A> в видеопамяти", b"A>" in vid, True)
check("загрузка в пределах шагов", steps < BOOT_CAP, True)
print(f"     [boot: шагов={steps}]")
check("после загрузки RAM C400 = CCP (C3 27 C7)",
      [bus.read(0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("после загрузки RAM DA00 = BIOS (C3 7E DA)",
      [bus.read(0xDA00 + i) for i in range(3)], [0xC3, 0x7E, 0xDA])
check("после загрузки RAM F500 = TERM (C3 49 F5)",
      [bus.read(0xF500 + i) for i in range(3)], [0xC3, 0x49, 0xF5])
check("образ квазидиска не изменён загрузкой (драйвер-банк 1 WBOOT CCP @0)",
      [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("образ квазидиска: каталог CH @1800 не изменён",
      [qd.read_bank(1, 0x1800 + i) for i in range(9)], [0x00] + [ord(c) for c in "CH      "])
check("маска квазидиска возвращена в FF", bus.io_read(0x40), 0xFF)

# =====================================================================
section("3. Сценарий от A>: DIR (каталог 19 программ) и DUMP CH.COM (hex-дамп + возврат)")
# =====================================================================
# --- DIR: встроенная intrinsic-команда CCP печатает каталог (19 программ) ---
type_string(kb, "DIR", emu)
type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
# Ждём появления последней программы каталога (FORLIB, слот 18) — DIR напечатан полностью.
expected_names = [n for n, _, _, _ in FILES]
vid, steps = run_until(bus, emu, lambda v: b"FORLIB" in v, DIR_CAP)
check("DIR напечатал каталог (все имена из FILES в выводе)",
      all(n.encode() in vid for n in expected_names), True)
check("DIR напечатал каталог (не менее 18 меток .COM)",
      vid.count(b"COM") >= 18, True)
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
check("драйвер-банк 1 по-прежнему содержит WBOOT-регион (CCP @0000)",
      [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("драйвер-банк 2 по-прежнему содержит данные (блоки 29..60)",
      any(qd.read_bank(2, 0x0000 + i) for i in range(64)), True)
check("монитор ПЗУ по-прежнему цел @F800", bus.read(0xF800), 0xC3)

# bus.reset(): RAM-регион восстанавливает RAM-образ из initial_data (образ
# предзагружен профилем), квазидиск сохраняет образ в драйвер-банках (QuasiDisk.reset
# банки не очищает, маска → FF).
bus.reset()
check("bus.reset(): RAM-образ восстановлен — вектор @0000 (C3 00 DA)",
      [bus.read(i) for i in range(3)], [0xC3, 0x00, 0xDA])
check("bus.reset(): RAM C400 = CCP (образ предзагружен, не пуст)",
      [bus.read(0xC400 + i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("bus.reset(): образ в драйвер-банке 1 квазидиска сохранён (WBOOT CCP @0)",
      [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("bus.reset(): драйвер-банк 3 квазидиска — данные сохранены",
      any(qd.read_bank(3, 0x0000 + i) for i in range(64)), True)
check("bus.reset(): маска квазидиска FF", bus.io_read(0x40), 0xFF)

# =====================================================================
print("\n" + "=" * 60)
print(f"ИТОГ: {passed}/{passed + failed} проверок пройдено")
print("=" * 60)
sys.exit(1 if failed else 0)