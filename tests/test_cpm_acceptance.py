"""
Приёмка образа CP/M micro80_cpm_full по пунктам B3/B4/B5/B7 чек-листа
(CPM_REVIEW_CHECKLIST.md, раздел B «Проверка образа»), схема 2026-12-18:
образ квазидиска РОВНО 256 КиБ (4 файла-банка × 64 КиБ) + отдельный RAM-образ 64 КиБ.

Сценарий (headless, QT offscreen, реальный Keyboard8x8), одна сессия:
  B7. Карта адресов ядра не смещена: вектор JP DA00@0000, CCP@C400, BDOS@CC00,
      BIOS@DA00, TERM@F500, монитор ROM@F800; WBOOT-регион квазидиска
      (драйвер-банк 1): CCP@0x0000 + BDOS@0x0800.
  B4. Неизвестная команда FOOBAR -> comerr «FOOBAR?» -> новый промпт «A>» ->
      DIR работоспособен (каталог из 19 имён конфигурации C1).
  B3. DUMP CH.COM: hex-дамп на экране сверяется с байтами ch.com В ОБРАЗЕ
      (независимая сверка «образ vs дамп»: строки экрана == байты файла в
      драйвер-банке 1 по геометрии C1) и с исходным файлом _ref_micro80.
  B5. DUMP PIP.COM: чтение файла через границу блока 2048 Б (строки 07F0/0800
      непрерывны и совпадают с байтами образа на границе блоков 8/9 файла);
      STAT -> «A: R/W, SPACE: 60k» (30 свободных блоков × 2 КиБ; DPB хранит
      dks-1 = 122, отсюда 60k, а не 62k — конвенция DPB CP/M 2.2).

Методика: после каждой команды — run_until по появлению ожидаемого вывода в
видеопамяти VT-52 (E800-EFFF, 64×32); ввод — type_string/type_key по раскладке
layouts/micro80.json (Enter = (7,4)). Строки дампа парсятся регулярным
выражением «ADDR XX XX ...» (16 байт на строку, адрес = смещение в файле).

Запуск: python tests/test_cpm_acceptance.py
"""
import os
import re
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
VIDEO_ROWS, VIDEO_COLS = 32, 64
CHUNK = 20000
BOOT_CAP = 600000       # предел шагов до приглашения «A>»
CMD_CAP = 400000        # предел шагов на FOOBAR? / каталог DIR
DUMP_CAP = 1500000      # предел шагов на отрисовку строк DUMP CH.COM
STAT_CAP = 2000000      # предел шагов на завершение DUMP CH.COM + вывод STAT
PIP_CAP = 6000000       # предел шагов на строки границы блока DUMP PIP.COM
SETTLE = 3000           # выдержка между клавишами (в темпе потребления терминала)

# Каталог конфигурации C1: 19 программ (13 базовых + DDT/M80/L80/LIB80/F80/FORLIB).
FULL_SET = ["CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP",
            "ED", "SUBMIT", "LOAD", "ASM", "POWER", "SYSGEN", "BASIC",
            "DDT", "M80", "L80", "LIB80", "F80", "FORLIB"]

# Геометрия C1 (блок N -> дорожка t=6+2N; файл-банк = floor(t/64); загрузчик
# раскладывает файл-банк 0 в драйвер-банк 1 квазидиска):
CH_BASE = 0x2000        # CH.COM — блок 1, дорожка 8 (файл-банк 0 -> драйвер-банк 1)
PIP_BASE = 0x5800       # PIP.COM — блоки 8-11, дорожки 22-29 (тот же драйвер-банк 1)
QD_BANK = 1             # драйвер-банк квазидиска для данных файла-банка 0

DUMP_LINE_RE = re.compile(r'^([0-9A-F]{4}) ((?:[0-9A-F]{2} ?){1,16})\s*$')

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


def parse_dump_lines(vid_bytes):
    """Разобрать видеопамять на строки hex-дампа «ADDR XX XX ...» (16 Б/строка).

    Возвращает список (адрес, [байты]); незавершённые/чужие строки отбрасываются.
    """
    text = vid_bytes.decode('latin-1')
    out = []
    for r in range(VIDEO_ROWS):
        row = text[r * VIDEO_COLS:(r + 1) * VIDEO_COLS].rstrip()
        m = DUMP_LINE_RE.match(row)
        if m:
            out.append((int(m.group(1), 16), [int(x, 16) for x in m.group(2).split()]))
    return out


PROFILE = "micro80_cpm_full"
section(f"Профиль {PROFILE}: приёмка B7/B4/B3/B5 (схема 256 КиБ + RAM-образ)")
system, emu = make_system(PROFILE)
bus = system.bus
kb = system.devices["Keyboard"]
qd = system.devices["QuasiDisk"]

# ── B7. Карта адресов ядра не смещена ────────────────────────────────────────
# RAM-образ грузется напрямую в регион RAM профиля (file=); квазидиск — отдельный
# образ 256 КиБ. Векторы подтверждают: CCP@C400, BDOS@CC00, BIOS@DA00, TERM@F500,
# монитор@F800, вектор сброса JP DA00@0000; WBOOT-регион квазидиска (драйвер-банк 1):
# CCP@0x0000 + BDOS@0x0800.
# B7.1 Статическая карта (до запуска): профильный загрузчик размещает RAM-образ
#     и ROM, образ квазидиска — в драйвер-банке; векторы проставлены сборщиком.
check("[B7] вектор сброса @0000 = JP DA00 (C3 00 DA)",
      bytes(bus.read(i) for i in range(0, 3)), bytes([0xC3, 0x00, 0xDA]))
check("[B7] CCP@C400 = JMP C727 (C3 27 C7)",
      bytes(bus.read(i) for i in range(0xC400, 0xC403)), bytes([0xC3, 0x27, 0xC7]))
check("[B7] BDOS@CC00 = 00×6 + JMP CC11 (C3 11)",
      bytes(bus.read(i) for i in range(0xCC00, 0xCC08)), bytes([0, 0, 0, 0, 0, 0, 0xC3, 0x11]))
check("[B7] BIOS@DA00 = JMP DA7E (C3 7E DA)",
      bytes(bus.read(i) for i in range(0xDA00, 0xDA03)), bytes([0xC3, 0x7E, 0xDA]))
check("[B7] TERM@F500 = JMP F549 (C3 49 F5)",
      bytes(bus.read(i) for i in range(0xF500, 0xF503)), bytes([0xC3, 0x49, 0xF5]))
check("[B7] монитор ROM@F800 = JMP F81B (C3 1B F8)",
      bytes(bus.read(i) for i in range(0xF800, 0xF803)), bytes([0xC3, 0x1B, 0xF8]))
check("[B7] WBOOT квазидиска (драйвер-банк 1): CCP@0x0000 = C3 27 C7",
      bytes(qd.read_bank(QD_BANK, i) for i in range(0, 3)), bytes([0xC3, 0x27, 0xC7]))
check("[B7] WBOOT квазидиска (драйвер-банк 1): BDOS@0x0800 = 00×6 + C3 11",
      bytes(qd.read_bank(QD_BANK, 0x800 + i) for i in range(8)),
      bytes([0, 0, 0, 0, 0, 0, 0xC3, 0x11]))

# B7.2 Запуск: при sign-on рутина GOCPM BIOS перенаправляет вектор сброса на свой
#     warm-boot вход (JP DA03 → DA36, WBOOT-вход) — статическая карта уже
#     проверена выше, здесь подтверждаем, что запуск не сместил ядро.
emu.set_pc(0x0000)
vid, steps = run_until(bus, emu, lambda v: b"A>" in v, BOOT_CAP)
check("[B7] sign-on достиг приглашения A>", b"A>" in vid, True)
check("[B7] sign-on в пределах шагов", steps < BOOT_CAP, True)
check("[B7] после запуска GOCPM ставит warm-boot вектор @0000 = JP DA03 (C3 03 DA)",
      bytes(bus.read(i) for i in range(0, 3)), bytes([0xC3, 0x03, 0xDA]))
print(f"     [boot: шагов={steps}]")

# ── B4. Неизвестная команда -> comerr -> новый промпт -> DIR ─────────────────
emu.run(5000)  # стабилизация сканирования клавиатуры перед вводом
type_string(kb, "FOOBAR", emu)
type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
vid, steps = run_until(bus, emu, lambda v: b"FOOBAR?" in v, CMD_CAP)
check("[B4] comerr напечатал «FOOBAR?» (новый промпт после неизвестной команды)",
      b"FOOBAR?" in vid, True)
check("[B4] обработка FOOBAR в пределах шагов", steps < CMD_CAP, True)
print(f"     [FOOBAR: шагов={steps}]")

type_string(kb, "DIR", emu)
type_key(kb, 7, 4, emu)
vid, steps = run_until(bus, emu,
                       lambda v: all(n.encode() in v for n in FULL_SET), CMD_CAP)
check(f"[B4] DIR после FOOBAR печатает каталог ({len(FULL_SET)} имён)",
      all(n.encode() in vid for n in FULL_SET), True)
check("[B4] DIR после FOOBAR в пределах шагов", steps < CMD_CAP, True)
print(f"     [DIR: шагов={steps}]")

# ── B3. DUMP CH.COM: дамп на экране == байты ch.com в образе («образ vs дамп») ─
emu.run(5000)
type_string(kb, "DUMP CH.COM", emu)
type_key(kb, 7, 4, emu)
vid, steps = run_until(bus, emu,
                       lambda v: len(parse_dump_lines(v)) >= 8, DUMP_CAP)
lines = parse_dump_lines(vid)
check("[B3] DUMP CH.COM: на экране >= 8 строк hex-дампа", len(lines) >= 8, True)
print(f"     [DUMP CH.COM: строк на экране={len(lines)}, шагов={steps}]")

img_ch = bytes(qd.read_bank(QD_BANK, CH_BASE + i) for i in range(0x400))
mismatch = [(a, bs) for (a, bs) in lines if a + len(bs) <= len(img_ch)
            and bs != list(img_ch[a:a + len(bs)])]
check("[B3] все строки дампа == байты CH.COM в образе (адрес = смещение файла)",
      mismatch, [])
# Каталог _ref_micro80 мог быть перенесён в c:\AI\CP_M (реорганизация 2026-12-22)
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_candidates = [
    os.path.join(_root, "_ref_micro80", "github", "com", "CH.COM"),
    r"c:\AI\CP_M\ref_micro80\github\com\CH.COM",
]
src_path = next((c for c in _candidates if os.path.exists(c)), _candidates[0])
with open(src_path, 'rb') as f:
    src_ch = f.read()
check("[B3] байты CH.COM в образе == исходный файл _ref_micro80/github/com/CH.COM",
      img_ch[:len(src_ch)] == src_ch, True)

# ── B5. STAT: сводка по диску ────────────────────────────────────────────────
# Ввод STAT буферизуется, пока DUMP CH.COM дорисовывается; вывод появится после.
type_string(kb, "STAT", emu)
type_key(kb, 7, 4, emu)
vid, steps = run_until(bus, emu, lambda v: b"SPACE: 60k" in v, STAT_CAP)
check("[B5] STAT: «A: R/W» на экране", b"A: R/W" in vid, True)
check("[B5] STAT: «SPACE: 60k» (30 свободных блоков × 2 КиБ; DPB dks-1=122)",
      b"SPACE: 60k" in vid, True)
print(f"     [STAT: шагов={steps}]")

# ── B5. DUMP PIP.COM: чтение через границу блока 2048 Б ──────────────────────
# PIP.COM = 7424 Б (блоки 8-11): строка 07F0 — конец блока 8 (дорожка 22-23),
# строка 0800 — начало блока 9 (дорожка 24). Непрерывность и совпадение с образом
# на границе подтверждают, что BDOS-чтение через границу блока 2048 Б корректно.
type_string(kb, "DUMP PIP.COM", emu)
type_key(kb, 7, 4, emu)
vid, steps = run_until(
    bus, emu,
    lambda v: {0x7F0, 0x800} <= {a for (a, _) in parse_dump_lines(v)}, PIP_CAP)
lines = parse_dump_lines(vid)
by_addr = {a: bs for (a, bs) in lines}
img_pip = bytes(qd.read_bank(QD_BANK, PIP_BASE + i) for i in range(0x1000))
check("[B5] DUMP PIP.COM: строка 07F0 (конец блока 8) == образ",
      by_addr.get(0x7F0), list(img_pip[0x7F0:0x800]))
check("[B5] DUMP PIP.COM: строка 0800 (начало блока 9, граница 2048 Б) == образ",
      by_addr.get(0x800), list(img_pip[0x800:0x810]))
print(f"     [DUMP PIP.COM: граница блока отрисована, шагов={steps}]")

print("\n" + "=" * 60)
print(f"ИТОГ: {passed} passed, {failed} failed")
print("=" * 60)
sys.exit(1 if failed else 0)