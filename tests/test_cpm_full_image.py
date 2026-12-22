"""
Тест полного образа CP/M 2.2 (профиль micro80_cpm_full): поставка из 19 программ (C1).

СХЕМА 2026-12-18: образ квазидиска РОВНО 256 КиБ (4 банка × 64 КиБ, дорожки 0-255,
геометрия C1: dks=123, ofs=6, bls=2048); RAM-образ базовой CP/M — ОТДЕЛЬНЫЙ артефакт
images/micro80_cpm_ram.img (64 КиБ). Банка RAM-образа внутри квазидиска НЕТ.

Артефакты:
  * images/micro80_cpm_full.img — образ квазидиска, 262144 Б (4 × 64 КиБ). Файл-банк k
    = дорожки 64k..64k+63; загрузчик раскладывает файл-банки 0-3 в драйвер-банки 1-4
    (штатный SETTRK: дорожки 0-63→FD/банк 1, 64-127→FB/банк 2, 128-191→F7/банк 3,
    192-255→EF/банк 4; драйвер-банк 0 / маска FE не используется).
      драйвер-банк 1: WBOOT CCP@0x0000 + BDOS@0x0800 (дорожки 0-5), каталог @0x1800,
                      блоки данных 1..28;
      драйвер-банк 2: блоки данных 29..60; драйвер-банк 3: блоки 61..92;
      драйвер-банк 4: свободный запас (нули).
  * images/micro80_cpm_ram.img — RAM-образ 65536 Б: вектор JP DA00@0, CCP@C400,
    BDOS@CC00, BIOS@DA00, TERM@F500, EK_ADR@F75A=E800, каталог @1800 (19 записей),
    блоки данных 1..20 @2000, ALV@DC07 + DPB dks=123 @DB75. Грузится напрямую в регион
    RAM профиля (плоская загрузка 8080-ci: PC=0 → JP DA00 → BOOT → CCP «A>»).

Проверяется:
  1. Профиль и образы: RAM-регион 0000-F7FF с RAM-образом (вектор JP DA00, система,
     EK_ADR, ALV/DPB, каталог 19 программ); квазидиск (образ 256 КиБ в драйвер-банках
     1-4: WBOOT/каталог/данные); устройства зарегистрированы; монитор ПЗУ цел.
  2. Загрузка: PC=0000 → RAM-образ (JP DA00) → BIOS BOOT → «A>» в видеопамяти VT-52.
  3. Сценарий от «A>»: DIR печатает каталог (имена 19 программ в видеопамяти).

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
DIR_CAP = 400000       # предел шагов на DIR (каталог из 19 программ)

# Ожидаемые программы полного образа поставки (19, конфигурация C1).
EXPECTED = ["CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP", "ED", "SUBMIT",
            "LOAD", "ASM", "POWER", "SYSGEN", "BASIC",
            "DDT", "M80", "L80", "LIB80", "F80", "FORLIB"]

passed = 0
failed = 0


def check(name, actual, expected):
    global passed, failed
    if actual == expected:
        print(f"  ✅ {name}")
        passed += 1
    else:
        print(f"  ❌ {name}: ожидалось {expected!r}, получено {actual!r}")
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
    """Нажать клавишу (row,col), дать монитору отсканировать, отпустить."""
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
    """Имена файлов из каталога квазидиска @1800 (записи по 32 Б)."""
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
section("1. Профиль micro80_cpm_full: RAM-образ + образ квазидиска 256 КиБ")
# =====================================================================
system, emu = make_system()
bus = system.bus
qd = system.devices["QuasiDisk"]
kb = system.devices["Keyboard"]

ram = next(r for r in bus.memory_regions
           if getattr(r, "start", None) == 0x0000 and getattr(r, "end", None) == 0xF7FF)
check("RAM-регион 0000-F7FF", (ram.start, ram.end), (0x0000, 0xF7FF))
# RAM-образ (отдельный артефакт) загружен напрямую в регион RAM (file= профиля).
check("RAM-образ: вектор сброса @0000 = JP DA00 (C3 00 DA)",
      [bus.read(i) for i in range(3)], [0xC3, 0x00, 0xDA])
check("RAM-образ: CCP @C400 (JMP C727)", [bus.read(0xC400 + i) for i in range(3)],
      [0xC3, 0x27, 0xC7])
check("RAM-образ: BDOS @CC00 (6x00 + JMP CC11)",
      [bus.read(0xCC00 + i) for i in range(8)], [0, 0, 0, 0, 0, 0, 0xC3, 0x11])
check("RAM-образ: BIOS @DA00 (JP DA7E)", [bus.read(0xDA00 + i) for i in range(3)],
      [0xC3, 0x7E, 0xDA])
check("RAM-образ: TERM @F500 (JP F549)", [bus.read(0xF500 + i) for i in range(3)],
      [0xC3, 0x49, 0xF5])
check("RAM-образ: EK_ADR @F75A = E800 (позиция курсора VT52)",
      [bus.read(0xF75A + i) for i in range(2)], [0x00, 0xE8])
check("RAM-образ: ALV @DC07 != все 0xFF (корень краша ED устранён)",
      any(bus.read(0xDC07 + i) != 0xFF for i in range(16)), True)
check("RAM-образ: DPB dks=123 (dks-1=0x7A @DB75-76)",
      [bus.read(0xDB75), bus.read(0xDB76)], [0x7A, 0x00])
check("RAM-образ: каталог @1800 — первая запись CH.COM",
      [bus.read(0x1800 + i) for i in range(9)], [0x00] + [ord(c) for c in "CH      "])
# Устройства и монитор ПЗУ.
check("квазидиск в профиле", "QuasiDisk" in system.devices, True)
check("лента в профиле", "Tape" in system.devices, True)
check("клавиатура в профиле", "Keyboard" in system.devices, True)
check("монитор ПЗУ не тронут @F800 (C3 1B F8)",
      [bus.read(0xF800 + i) for i in range(3)], [0xC3, 0x1B, 0xF8])
# Образ квазидиска (256 КиБ) в драйвер-банках 1-4.
check(" квазидиск, драйвер-банк 1: WBOOT CCP @0x0000 (JMP C727)",
      [qd.read_bank(1, i) for i in range(3)], [0xC3, 0x27, 0xC7])
check("квазидиск, драйвер-банк 1: WBOOT BDOS @0x0800 (не нули)",
      any(qd.read_bank(1, 0x0800 + i) for i in range(8)), True)
check("квазидиск, драйвер-банк 1: каталог @1800 содержит все 19 программ",
      [p for p in EXPECTED if not any(n.startswith(p + '.') for n in catalog_names(qd, 1))], [])
check("квазидиск, драйвер-банк 1: блоки данных @2000 не нули",
      any(qd.read_bank(1, 0x2000 + i) for i in range(64)), True)
check("квазидиск, драйвер-банк 2: блоки данных @0000 не нули",
      any(qd.read_bank(2, 0x0000 + i) for i in range(64)), True)
check("квазидиск, драйвер-банк 3: блоки данных @0000 не нули",
      any(qd.read_bank(3, 0x0000 + i) for i in range(64)), True)
check("квазидиск, драйвер-банк 4: свободный запас (нули)",
      all(qd.read_bank(4, a) == 0 for a in (0x0000, 0x2000, 0xF800)), True)
check("квазидиск: каталог драйвер-банка 1 == каталог RAM-образа",
      bytes(qd.read_bank(1, 0x1800 + i) for i in range(2048)) ==
      bytes(bus.read(0x1800 + i) for i in range(2048)), True)

# =====================================================================
section("2. Загрузка RAM-образа CP/M до приглашения A> (видео VT-52)")
# =====================================================================
emu.set_pc(0x0000)  # RAM-образ @0000: вектор JP DA00 → BIOS BOOT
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

# =====================================================================
section("3. Сценарий от A>: DIR печатает каталог полного образа (19 программ)")
# =====================================================================
emu.run(5000)  # стабилизация сканирования клавиатуры перед вводом команды
type_string(kb, "DIR", emu)
type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
vid, steps = run_until(bus, emu, lambda v: b"FORLIB" in v, DIR_CAP)  # ждём последнюю программу каталога
dir_names = [nm for nm in EXPECTED if nm.encode() in vid]
check("DIR напечатал каталог: не менее 10 из 19 имён", len(dir_names) >= 10, True)
print(f"     [DIR: шагов={steps}; имён={len(dir_names)}: {dir_names}]")
check("DIR: базовые и C1-имена на экране (CH, STAT, PIP, ED, BASIC, DDT, M80, FORLIB)",
      all(nm.encode() in vid for nm in ("CH", "STAT", "PIP", "ED", "BASIC", "DDT", "M80", "FORLIB")),
      True)

# =====================================================================
print("\n" + "=" * 60)
print(f"ИТОГ: {passed}/{passed + failed} проверок пройдено")
print("=" * 60)
sys.exit(1 if failed else 0)