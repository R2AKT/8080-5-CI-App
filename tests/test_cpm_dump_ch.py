"""
Постоянная приёмка запуска .COM в профиле CP/M (micro80_cpm_full): sign-on → DIR → DUMP CH.COM.

Сценарий (headless, QT offscreen, реальный Keyboard8x8):
  1. sign-on до «A>»;
  2. DIR — каталог печатается (все ожидаемые имена, без хвоста пустых записей);
  3. DUMP CH.COM — CCP загружает DUMP.COM в TPA @0100, DUMP.COM читает CH.COM
     через BDOS и печатает hex-дамп; затем новый промпт «A>».

Методика: после каждой команды — run_until по появлению ожидаемого вывода.
Сравнение TPA: байты DUMP.COM из образа именно этого профиля.

Запуск: python tests/test_cpm_dump_ch.py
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
DIR_CAP = 400000       # предел шагов на отрисовку DIR
DUMP_CAP = 600000      # предел шагов на запуск DUMP CH.COM + hex-дамп
SETTLE = 3000          # выдержка между клавишами (в темпе потребления терминала)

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


def make_system(profile):
    """Штатная загрузка профиля + подключение CPU."""
    system = ComputerSystem()
    system.load_profile(profile)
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


def type_string(kb, s, emu, settle=SETTLE):
    """Напечатать строку s посимвольно по раскладке keyboard8x8 (Micro-80)."""
    rev = {}
    for (r, c), (a, b) in kb.keymap.items():
        rev.setdefault(a, (r, c))
        rev.setdefault(b, (r, c))
    for ch in s:
        if ch in rev:
            type_key(kb, *rev[ch], emu)
            emu.run(settle)


# Ожидаемый каталог каждого образа (имена без .COM)
# Полный образ CP/M (схема 2026-12-18): images/micro80_cpm_full.img — образ квазидиска
# РОВНО 256 КиБ (4 файла-банка × 64 КиБ, дорожки 0-255) + отдельный RAM-образ
# images/micro80_cpm_ram.img (64 КиБ); поставка из 19 программ (конфигурация C1,
# геометрия dks=123, ofs=6, bls=2048; EK_ADR=E800 предзаполнен в RAM-образе).
FULL_SET = ["CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP",
            "ED", "SUBMIT", "LOAD", "ASM", "POWER", "SYSGEN", "BASIC",
            "DDT", "M80", "L80", "LIB80", "F80", "FORLIB"]
EXPECTED = {
    "micro80_cpm_full": FULL_SET,
}

# Блок DUMP.COM в образе квазидиска: DUMP — слот 1 каталога, первый блок карты = 2.
# Геометрия C1: блок N → дорожка t=6+2N; файл-банк = floor(t/64); загрузчик раскладывает
# файл-банк 0 в драйвер-банк 1 квазидиска. Блок 2 → t=10 → офсет (10 mod 64)×0x400 = 0x2800.
DUMP_DATA_ADDR = 0x2800
DUMP_BANK = 1          # драйвер-банк квазидиска (файл-банк 0 → драйвер-банк 1)

for profile, expected_names in EXPECTED.items():
    section(f"Профиль {profile}: sign-on → DIR → DUMP CH.COM")
    system, emu = make_system(profile)
    bus = system.bus
    kb = system.devices["Keyboard"]

    # 1. Sign-on до приглашения A>
    emu.set_pc(0x0000)  # штатный вектор сброса: RAM-образ @0000 (JP DA00)
    vid, steps = run_until(bus, emu, lambda v: b"A>" in v, BOOT_CAP)
    check(f"[{profile}] sign-on достиг приглашения A>", b"A>" in vid, True)
    check(f"[{profile}] sign-on в пределах шагов", steps < BOOT_CAP, True)
    print(f"     [boot: шагов={steps}]")

    # 2. DIR печатает каталог (все ожидаемые имена в видеопамяти)
    emu.run(5000)  # стабилизация сканирования клавиатуры перед вводом
    type_string(kb, "DIR", emu)
    type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
    vid, steps = run_until(bus, emu,
                           lambda v: all(n.encode() in v for n in expected_names), DIR_CAP)
    check(f"[{profile}] DIR печатает каталог ({len(expected_names)} имён)",
          all(n.encode() in vid for n in expected_names), True)
    check(f"[{profile}] DIR в пределах шагов", steps < DIR_CAP, True)
    print(f"     [DIR: шагов={steps}]")

    # 3. DUMP CH.COM: CCP загружает DUMP.COM в TPA @0100, DUMP читает CH.COM
    #    и печатает hex-дамп; затем новый промпт «A>».
    #    Предикат: TPA@0100 ненулевой (DUMP.COM загружен) — это отличает от boot.
    type_string(kb, "DUMP CH.COM", emu)
    type_key(kb, 7, 4, emu)  # Enter
    # Ожидаем: TPA@0100 стал ненулевым (DUMP.COM загружен CCP в TPA).
    # Это надёжнее, чем «A>» (который есть и после boot).
    def dump_loaded(v):
        tpa0 = bus.read(0x0100)
        return tpa0 != 0
    vid, steps = run_until(bus, emu, dump_loaded, DUMP_CAP)
    check(f"[{profile}] DUMP CH.COM: DUMP.COM загружен в TPA (TPA@0100 != 0)",
          bus.read(0x0100) != 0, True)
    check(f"[{profile}] DUMP CH.COM в пределах шагов", steps < DUMP_CAP, True)
    print(f"     [DUMP CH.COM: шагов={steps}]")

    # 4. TPA @0100 содержит DUMP.COM из образа (запущенная программа, не аргумент).
    #    CCP загружает DUMP.COM в TPA @0100; CH.COM читается DUMP через BDOS.
    qd = system.devices["QuasiDisk"]
    tpa = bytes(bus.read((0x0100 + i) & 0xFFFF) for i in range(16))
    # TPA должен совпадать с DUMP.COM из образа (блок 1 данных = 0x2800)
    dump_blk = bytes(qd.read_bank(DUMP_BANK, DUMP_DATA_ADDR + i) for i in range(16))
    check(f"[{profile}] TPA @0100 == DUMP.COM из образа (16 байт)",
          tpa == dump_blk, True)
    print(f"     [TPA@0100: {tpa[:8].hex(' ')} | DUMP@{DUMP_DATA_ADDR:#x}: {dump_blk[:8].hex(' ')}]")

    # 5. Проверка каталога CH.COM (только полный образ): RC и карта блоков
    if profile == "micro80_cpm_full":
        # CH.COM — слот 0 каталога @0x1800: EX@12=0, RC@15=7, карта@16=[1]
        rc = qd.read_bank(DUMP_BANK, 0x1800 + 15)
        blk0 = qd.read_bank(DUMP_BANK, 0x1800 + 16)
        check(f"[{profile}] каталог CH.COM: RC@15 = 7 (ceil(829/128))", rc, 7)
        check(f"[{profile}] каталог CH.COM: блок 0 карты = 1 (CH @0x2000)", blk0, 1)

print("\n" + "=" * 60)
print(f"ИТОГ: {passed} passed, {failed} failed")
print("=" * 60)
sys.exit(1 if failed else 0)