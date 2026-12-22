"""
Интерактивная приёмка CP/M 2.2 (профиль micro80_cpm_full): пользовательский цикл
с вводом с клавиатуры — sign-on → DIR → команда с аргументами.

Эталонный сценарий — скриншот приёмки в GUI (c:\\AI\\CP_M\\8080-5 CI_app_CP_M.png):
    A>DIR            -> каталог 19 программ поставки (C1);
    A>DUMP DUMP.COM  -> команда с аргументом принята к разбору.

Проверяется (headless, QT offscreen):
  1. Sign-on: загрузка до приглашения «A>» в видеопамяти VT-52 (в пределах шагов).
  2. DIR: ввод команды с клавиатуры (layouts/micro80.json) печатает каталог.
  3. DUMP DUMP.COM: ввод команды с аргументом — полный echo в видеопамяти.
  4. Выполнение программы: DUMP.COM загружается в TPA @0100 и выполняется —
     на экране hex-дамп собственного файла («0000 21 00 00 39...»).

Ввод — реальным устройством Keyboard8x8 (очередь нажатий FIFO, consume-on-detect);
посимвольный набор с выдержкой (settle) — каждая клавиша обрабатывается CPU до
следующей (терминал потребляет ~1 клавишу / 20k шагов).

Загрузка и выполнение внешнего .COM происходят в headless-режиме штатно: CCP разбирает
команду, BDOS читает файл в TPA @0100 по каталогу (EX@12, RC@15, карта блоков @16-31,
блок N → дорожка 6+2N (файл-банк floor(t/64), офсет (t mod 64)×0x400)),
программа выполняется и печатает результат (DUMP —
hex-дамп файла). Проверка echo + выполнения подтверждает весь пользовательский цикл
от ввода с клавиатуры до вывода программы.

Запуск: python tests/test_cpm_interactive.py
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
CMD_CAP = 600000       # предел шагов на ввод команды с аргументами (echo + разбор)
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
    """Крутить чанками, пока done(видео, очередь) или предел шагов."""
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
    первый символ команды дублируется (артефакт сканирования клавиатуры).
    """
    kb.press_key(row, col)
    emu.run(press)
    kb.release_key(row, col)
    emu.run(release)


def type_string(kb, s, emu, settle=SETTLE):
    """Напечатать строку s посимвольно по раскладке keyboard8x8 (Micro-80).

    Выдержка settle между клавишами: терминал потребляет ~1 клавишу / 20k шагов,
    очередь нажатий буферизует нажатия быстрее темпа потребления.
    """
    rev = {}
    for (r, c), (a, b) in kb.keymap.items():
        rev.setdefault(a, (r, c))
        rev.setdefault(b, (r, c))
    for ch in s:
        if ch in rev:
            type_key(kb, *rev[ch], emu)
            emu.run(settle)


# =====================================================================
section("1. Sign-on: загрузка полного образа до приглашения A>")
# =====================================================================
system, emu = make_system()
bus = system.bus
kb = system.devices["Keyboard"]

emu.set_pc(0x0000)  # штатный вектор сброса: RAM-образ @0000 (JP DA00)
vid, steps = run_until(bus, emu, lambda v: b"A>" in v, BOOT_CAP)
check("sign-on достиг приглашения A> в видеопамяти", b"A>" in vid, True)
check("sign-on в пределах шагов", steps < BOOT_CAP, True)
print(f"     [boot: шагов={steps}]")

# =====================================================================
section("2. Ввод DIR с клавиатуры: каталог 19 программ поставки")
# =====================================================================
emu.run(5000)  # стабилизация сканирования клавиатуры перед вводом
type_string(kb, "DIR", emu)
type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
vid, steps = run_until(bus, emu, lambda v: b"STAT" in v and b"PWRETOOL" in v, DIR_CAP)
check("DIR напечатал каталог: STAT и PWRETOOL в видеопамяти",
      (b"STAT" in vid, b"PWRETOOL" in vid), (True, True))
check("DIR в пределах шагов", steps < DIR_CAP, True)
print(f"     [DIR: шагов={steps}]")

# Дождемся завершения отрисовки каталога (экран стабилен), прежде чем
# вводить следующую команду: ввод во время отрисовки ломает echo терминала.
def wait_stable(cap=400000):
    st = 0
    prev = video_text(bus)
    while st < cap:
        emu.run(CHUNK)
        st += CHUNK
        cur = video_text(bus)
        if cur == prev:
            break
        prev = cur
    return st

stable_steps = wait_stable()
print(f"     [DIR отрисовка стабильна: +{stable_steps} шагов]")

# =====================================================================
section("3. Ввод DUMP DUMP.COM: команда с аргументом — echo и выполнение")
# =====================================================================
type_string(kb, "DUMP DUMP.COM", emu)
type_key(kb, 7, 4, emu)  # Enter

# Ждём: полный echo команды в видеопамяти И очередь нажатий опустошена
vid, steps = run_until(
    bus, emu,
    lambda v: (b"DUMP DUMP.COM" in v and len(kb._key_queue) == 0
               and b"0000 21 00" in v), CMD_CAP)
check("echo команды DUMP DUMP.COM полный в видеопамяти", b"DUMP DUMP.COM" in vid, True)
check("очередь нажатий опустошена (все клавиши потреблены)",
      len(kb._key_queue), 0)
check("ввод команды в пределах шагов", steps < CMD_CAP, True)
print(f"     [DUMP echo: шагов={steps}]")

# Выполнение программы: DUMP.COM загружен в TPA и запущен — на экране его
# собственный hex-дамп (первая строка «0000 21 00 00 39...»)
check("DUMP.COM загружен и выполнен: hex-дамп на экране",
      b"0000 21 00 00 39" in vid, True)

# =====================================================================
print("\n" + "=" * 60)
print(f"ИТОГ: {passed}/{passed + failed} проверок пройдено")
print("=" * 60)
sys.exit(1 if failed else 0)