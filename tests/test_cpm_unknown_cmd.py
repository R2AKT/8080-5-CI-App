"""
Постоянная приёмка ответа CP/M на неизвестную команду (оба профиля образа).

Сценарий (headless, QT offscreen, реальный Keyboard8x8): sign-on → ввод FOOBAR +
Enter → comerr печатает «FOOBAR?» → новый промпт «A>» → DIR работоспособен.

Регрессия, которую ловит тест: если в CCP staddr хранится аккумулятор вместо адреса
команды (STA вместо SHLD), comerr печатает мусор по мусорному адресу и «FOOBAR?»
не появляется — проверка «FOOBAR? в видеопамяти» падает. Эталонный фикс: shld staddr
(C48Ah) по адресу C645h в CCP@C400. (Негативный контроль на расходной копии со старым
байтом подтверждён: «FOOBAR?» отсутствует, вместо него мусор.)

Проверяется в профиле CP/M micro80_cpm_full (полная поставка 19 программ, конфигурация C1; первоначальная компактная версия удалена при консолидации):
  1. Sign-on: загрузка до приглашения «A>» в пределах шагов.
  2. FOOBAR → comerr печатает «FOOBAR?» (адрес команды, а не мусор).
  3. DIR после FOOBAR работает: каталог печатается (DUMP в видеопамяти) — промпт
     пригоден, CCP не упал.

Методика: после ввода команды — run_until по появлению ожидаемого вывода в
видеопамяти (прерывание по факту, а не по фиксированной выдержке). Это исключает
гонку «ввод во время отрисовки»: терминал потребляет ~1 клавишу / 20k шагов.

Запуск: python tests/test_cpm_unknown_cmd.py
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
CMD_CAP = 400000       # предел шагов на отрисовку вывода команды (FOOBAR? / каталог)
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


PROFILES = ["micro80_cpm_full"]

for profile in PROFILES:
    section(f"Профиль {profile}: неизвестная команда FOOBAR")
    system, emu = make_system(profile)
    bus = system.bus
    kb = system.devices["Keyboard"]

    # 1. Sign-on до приглашения A>
    emu.set_pc(0x0000)  # штатный вектор сброса: RAM-образ @0000 (JP DA00)
    vid, steps = run_until(bus, emu, lambda v: b"A>" in v, BOOT_CAP)
    check(f"[{profile}] sign-on достиг приглашения A>", b"A>" in vid, True)
    check(f"[{profile}] sign-on в пределах шагов", steps < BOOT_CAP, True)
    print(f"     [boot: шагов={steps}]")

    # 2. FOOBAR → comerr печатает «FOOBAR?» (run_until по появлению вывода)
    emu.run(5000)  # стабилизация сканирования клавиатуры перед вводом
    type_string(kb, "FOOBAR", emu)
    type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
    vid, steps = run_until(bus, emu, lambda v: b"FOOBAR?" in v, CMD_CAP)
    check(f"[{profile}] comerr напечатал «FOOBAR?» (адрес команды, не мусор)",
          b"FOOBAR?" in vid, True)
    check(f"[{profile}] обработка FOOBAR в пределах шагов", steps < CMD_CAP, True)
    print(f"     [FOOBAR: шагов={steps}]")

    # 3. DIR после FOOBAR работает (промпт пригоден, каталог печатается)
    type_string(kb, "DIR", emu)
    type_key(kb, 7, 4, emu)  # Enter
    vid2, steps2 = run_until(bus, emu, lambda v: b"DUMP" in v, CMD_CAP)
    check(f"[{profile}] DIR после FOOBAR печатает каталог (DUMP в видеопамяти)",
          b"DUMP" in vid2, True)
    check(f"[{profile}] DIR после FOOBAR в пределах шагов", steps2 < CMD_CAP, True)
    print(f"     [DIR: шагов={steps2}]")

print("\n" + "=" * 60)
print(f"ИТОГ: {passed} passed, {failed} failed")
print("=" * 60)
sys.exit(1 if failed else 0)