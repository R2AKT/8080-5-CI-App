"""
Тест полного образа CP/M 2.2 (профиль micro80_cpm_full): набор поставки из 13 программ.

ОБРАЗ images/micro80_cpm_full.img (524288 Б = 8 банков × 64 КиБ) — полный образ
квазидиска поставки CP/M 2.2:
  ядро (CCP @C400, BDOS @CC00, BIOS @DA00, терминал VT-52 @F500, вектор @0000 = JP DA00,
  EK_ADR @F75A = E800) + каталог @1800 из 13 программ + данные файлов (блоки 2048 Б):
  CH, DUMP, ROMDISK, PWRETOOL (утилиты Микро-80/ЮТ-88), STAT, PIP, ED, SUBMIT,
  LOAD, SYSGEN (стандартные CP/M 2.2) + ASM, POWER, BASIC. Не вошёл: DDT (исходник).

Загрузка — классическая схема квазидиска: 32-байтовый загрузчик images/micro80_cpm_boot0.bin
в RAM @0000 копирует банк 0 квазидиска в основную карту через стековые циклы и передаёт
управление BIOS (JMP DA00) → CCP «A>».

Проверяется:
  1. Профиль и образ: квазидиск содержит полный образ (вектор JP DA00, система размещена,
     EK_ADR = E800, каталог из 13 программ); загрузчик в RAM; устройства зарегистрированы.
  2. Загрузка: PC=0000 → загрузчик → RAM → «A>» в видеопамяти VT-52.
  3. Сценарий от «A>»: DIR печатает каталог (имена программ в видеопамяти).

Запуск: python tests/test_cpm_full_image.py
"""
import os
import sys

try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
except Exception:
    _app = None

from modules.system import ComputerSystem
from i8080_emulator import I8080Emulator

VIDEO_BASE, VIDEO_SIZE = 0xE800, 2048   # видеопамять символов VT-52 (64×32)
CHUNK = 20000
BOOT_CAP = 600000      # предел шагов до приглашения «A>»
DIR_CAP = 400000       # предел шагов на DIR (каталог из 13 программ)

# Ожидаемые программы полного образа поставки (имя без расширения, верхний регистр).
EXPECTED = ["CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP", "ED", "SUBMIT",
            "LOAD", "ASM", "POWER", "SYSGEN", "BASIC"]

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
    """Штатная загрузка профиля micro80_cpm_full + подключение CPU."""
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


def type_key(kb, row, col, emu, press=150, release=250):
    """Нажать клавишу (row,col), дать монитору отсканировать, отпустить.

    Короткое удержание + выдержка без автоповтора: при слишком долгом удержании
    первый символ команды дублируется (артефакт сканирования клавиатуры сразу после загрузки).
    """
    kb.press_key(row, col)
    emu.run(press)
    kb.release_key(row, col)
    emu.run(release)


def type_string(kb, s, emu):
    """Напечатать строку s по раскладке keyboard8x8 (Micro-80, layouts/micro80.json)."""
    rev = {}
    for (r, c), (a, b) in kb.keymap.items():
        rev.setdefault(a, (r, c))
        rev.setdefault(b, (r, c))
    for ch in s:
        if ch in rev:
            r, c = rev[ch]
            type_key(kb, r, c, emu)


def catalog_names(qd, bank):
    """Имена файлов из каталога квазидиска @1800 (записи по 32 Б: EX, FN[1:9], FT[9:12])."""
    names = []
    for idx in range(64):
        rec = 0x1800 + idx * 32
        entry = bytes(qd.read_bank(bank, rec + i) for i in range(32))
        if entry[0] == 0xE5:
            continue
        name = entry[1:9].decode('ascii', 'replace').strip('\x00 ').replace(' ', '').upper()
        ext = entry[9:12].decode('ascii', 'replace').strip('\x00 ').replace(' ', '').upper()
        if name:
            names.append(name + ('.' + ext if ext else ''))
    return names


# =====================================================================
section("1. Профиль micro80_cpm_full и полный образ на квазидиске")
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
check("квазидиск в профиле", "QuasiDisk" in system.devices, True)
check("лента в профиле", "Tape" in system.devices, True)
check("клавиатура в профиле", "Keyboard" in system.devices, True)
check("монитор ПЗУ не тронут @F800 (C3 1B F8)",
      [bus.read(0xF800 + i) for i in range(3)], [0xC3, 0x1B, 0xF8])

# Банк 0 — RAM-образ: вектор сброса + система + EK_ADR = E800.
check("банк 0: вектор сброса @0000 = JP DA00 (C3 00 DA)",
      [qd.read_bank(0, i) for i in range(3)], [0xC3, 0x00, 0xDA])
check("банк 0: CCP @C400 размещён (не нули)", any(qd.read_bank(0, 0xC400 + i) for i in range(8)), True)
check("банк 0: BDOS @CC00 размещён (не нули)", any(qd.read_bank(0, 0xCC00 + i) for i in range(8)), True)
check("банк 0: BIOS @DA00 размещён (не нули)", any(qd.read_bank(0, 0xDA00 + i) for i in range(8)), True)
check("банк 0: TERM @F500 размещён (не нули)", any(qd.read_bank(0, 0xF500 + i) for i in range(8)), True)
# EK_ADR @F75A = E800 предзаполнен в образе (системная переменная позиции курсора
# VT52-терминала; монитор ROM инициализирует её при первом выводе символа).
check("банк 0: EK_ADR @F75A = E800 (позиция курсора VT52)",
      [qd.read_bank(0, 0xF75A + i) for i in range(2)], [0x00, 0xE8])
# Банк 1 — дисковый WBOOT-регион: CCP @0000, BDOS @0800 + каталог + данные.
check("банк 1: WBOOT-регион CCP @0000 (JMP C727)",
      [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("банк 1: WBOOT-регион BDOS @0800 (не нули)", any(qd.read_bank(1, 0x0800 + i) for i in range(8)), True)
check("банк 1: блоки данных @2000 не нули", any(qd.read_bank(1, 0x2000 + i) for i in range(64)), True)
# Банки 2-4 — данные блоков 29-42, банки 5-7 — резерв (нули).
check("банк 2: блоки данных @2000 не нули", any(qd.read_bank(2, 0x2000 + i) for i in range(64)), True)
check("банки 3-7: резерв (нули)",
      all(qd.read_bank(b, a) == 0 for b in (3, 4, 5, 6, 7)
          for a in (0x0000, 0x2000, 0xF75A)), True)

# Каталог банка 0: все 13 ожидаемых программ присутствуют.
names0 = catalog_names(qd, 0)
missing = [p for p in EXPECTED if not any(n.startswith(p + '.') for n in names0)]
check("каталог банка 0 содержит все 13 программ поставки", missing, [])
check("каталог банка 1 содержит все 13 программ поставки",
      [p for p in EXPECTED if not any(n.startswith(p + '.') for n in catalog_names(qd, 1))], [])

# =====================================================================
section("2. Загрузка полного образа CP/M до приглашения A> (видео VT-52)")
# =====================================================================
emu.set_pc(0x0000)  # штатный вектор сброса: загрузчик в RAM
vid, steps = run_until(bus, emu, lambda v: b"A>" in v, BOOT_CAP)
check("загрузка достигла приглашения A> в видеопамяти", b"A>" in vid, True)
check("загрузка в пределах шагов", steps < BOOT_CAP, True)
print(f"     [boot: шагов={steps}]")
check("после загрузки RAM C400 = копия CCP (не нули)", any(bus.read(0xC400 + i) for i in range(8)), True)
check("после загрузки RAM DA00 = копия BIOS (не нули)", any(bus.read(0xDA00 + i) for i in range(8)), True)
check("банк 0 квазидиска не изменён загрузчиком (C400 не нули)",
      any(qd.read_bank(0, 0xC400 + i) for i in range(8)), True)

# =====================================================================
section("3. Сценарий от A>: DIR печатает каталог полного образа")
# =====================================================================
# Выдержка после загрузки: стабилизация сканирования клавиатуры перед вводом команды.
emu.run(5000)
type_string(kb, "DIR", emu)
type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
vid, steps = run_until(bus, emu, lambda v: b"STAT" in v and b"PWRETOOL" in v, DIR_CAP)
check("DIR напечатал каталог: STAT и PWRETOOL в видеопамяти",
      (b"STAT" in vid, b"PWRETOOL" in vid), (True, True))
print(f"     [DIR: шагов={steps}]")

# =====================================================================
print("\n" + "=" * 60)
print(f"ИТОГ: {passed}/{passed + failed} проверок пройдено")
print("=" * 60)
sys.exit(1 if failed else 0)
