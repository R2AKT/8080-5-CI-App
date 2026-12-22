# -*- coding: utf-8 -*-
r"""Контрольный поверхностный тест CP/M-образа: B1/B2/B6 (2026-12-22).

Лёгкая проверка пунктов CPM_REVIEW_CHECKLIST.md (полная приёмка — на стороне
CP/M-проекта; здесь — контрольный поверхностный уровень):
  B1. Каталог: 19 занятых слотов (C1), свободные записи с 0xE5 после последнего.
  B2. Формат каталога BDOS prokushev: EX@12=0, RC@15 = ceil(size/128),
      карта @16-31 (блок n -> 0x1800+n*2048); запись 32 Б: статус@0, FN[1:9],
      FT[9:12], EX@12, RC@15.
  B6. Запуск .COM из образа: CH печатает баннер «CHANGER …» на экране.

Статическая часть читает images/micro80_cpm_ram.img (каталог @1800);
сессия — headless-профиль micro80_cpm_full (минимальные хелперы дублируются,
т.к. test_cpm_acceptance не имеет __main__-гарда и не импортируется).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.system import ComputerSystem
from i8080_emulator import I8080Emulator

CHUNK = 20000
BOOT_CAP = 600000       # предел шагов до приглашения «A>»
CH_CAP = 1500000        # предел шагов до баннера CH
SETTLE = 3000           # выдержка между клавишами
VIDEO_BASE = 0xE800
VIDEO_SIZE = 2048
VIDEO_COLS = 64
IMG_RAM = os.path.join('images', 'micro80_cpm_ram.img')
CATALOG_ADDR = 0x1800
CATALOG_ENTRIES = 64
ENTRY_SIZE = 32
FULL_SET = ["CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP", "ED",
            "SUBMIT", "LOAD", "ASM", "POWER", "SYSGEN", "BASIC", "DDT",
            "M80", "L80", "LIB80", "F80", "FORLIB"]

_passed = 0
_failed = 0


def check(name, cond):
    global _passed, _failed
    if cond:
        _passed += 1
        print(f'  \u2705 PASS: {name}')
    else:
        _failed += 1
        print(f'  \u274c FAIL: {name}')


def section(title):
    print(f'\n== {title} ==')


def make_system(profile):
    system = ComputerSystem()
    system.load_profile(profile)
    emu = I8080Emulator({})
    system.connect_cpu(emu)
    return system, emu


def video_text(bus):
    return bytes(bus.read((VIDEO_BASE + i) & 0xFFFF) for i in range(VIDEO_SIZE))


def run_until(bus, emu, done, cap):
    steps = 0
    while steps < cap:
        emu.run(CHUNK)
        steps += CHUNK
        if done(video_text(bus)):
            break
    return video_text(bus), steps


def type_key(kb, row, col, emu, press=150, release=250):
    kb.press_key(row, col)
    emu.run(press)
    kb.release_key(row, col)
    emu.run(release)


def type_string(kb, s, emu, settle=SETTLE):
    rev = {}
    for (r, c), (a, b) in kb.keymap.items():
        rev.setdefault(a, (r, c))
        rev.setdefault(b, (r, c))
    for ch in s:
        if ch in rev:
            type_key(kb, *rev[ch], emu)
            emu.run(settle)


def catalog_entries(img):
    """64 записи каталога @1800 как списки байтов."""
    return [list(img[CATALOG_ADDR + i * ENTRY_SIZE:
                     CATALOG_ADDR + (i + 1) * ENTRY_SIZE])
            for i in range(CATALOG_ENTRIES)]


def main():
    # ── Статическая часть: B1/B2 по RAM-образу ──────────────────────────────
    section('B1/B2. Каталог RAM-образа (статически)')
    check('образ существует: ' + IMG_RAM, os.path.exists(IMG_RAM))
    if not os.path.exists(IMG_RAM):
        print('ИТОГО: пропуск — образ не найден')
        return 1
    img = open(IMG_RAM, 'rb').read()
    check('размер RAM-образа == 65536', len(img) == 65536)

    ents = catalog_entries(img)
    used = [i for i, e in enumerate(ents)
            if e[0] == 0x00 and bytes(e[1:9]).strip()]
    check('B1: занято 19 слотов (C1)', len(used) == 19)
    check('B1: имена занятых слотов == FULL_SET (19 программ)',
          sorted(bytes(e[1:9]).decode('ascii').strip() for e in
                 (ents[i] for i in used)) == sorted(FULL_SET))
    first_free = used[-1] + 1 if used else 0
    check('B1: первый свободный слот = 19, статус 0xE5',
          first_free == 19 and ents[first_free][0] == 0xE5)
    check('B1: все слоты после последнего занятого = 0xE5',
          all(ents[i][0] == 0xE5 for i in range(first_free, CATALOG_ENTRIES)))

    by_name = {bytes(e[1:9]).decode('ascii').strip(): i for i, e in enumerate(ents)}
    ch_i = by_name.get('CH')
    pip_i = by_name.get('PIP')
    check('каталог содержит CH и PIP', ch_i is not None and pip_i is not None)
    if ch_i is not None:
        ch = ents[ch_i]
        check('B2: CH FT[9:12] == COM', bytes(ch[9:12]) == b'COM')
        check('B2: CH EX@12 == 0', ch[12] == 0)
        check('B2: CH RC@15 в диапазоне 1..16 (файл ≤ 2 КиБ, 1 блок)',
              1 <= ch[15] <= 16)
        check('B2: CH map[16] == 1 (данные с блока 1 @2000)', ch[16] == 1)
    if pip_i is not None:
        pip = ents[pip_i]
        check('B2: PIP EX@12 == 0', pip[12] == 0)
        check('B2: PIP RC@15 == 58 (7424 Б = 58×128)', pip[15] == 58)
        check('B2: PIP map[16] == 8 (блоки 8-11)', pip[16] == 8)

    # ── Сессия: B6. Запуск CH из образа ─────────────────────────────────────
    section('B6. Сессия: запуск CH.COM из образа')
    system, emu = make_system('micro80_cpm_full')
    bus = system.bus
    kb = system.devices['Keyboard']
    vid, steps = run_until(bus, emu, lambda v: b'A>' in v, BOOT_CAP)
    check('B6: загрузка до приглашения A> (шагов=%d)' % steps, b'A>' in vid)
    type_string(kb, 'CH', emu)
    type_key(kb, 7, 4, emu)  # Enter (CR в раскладке Micro-80 = (7,4))
    vid, steps = run_until(bus, emu, lambda v: b'CHANGER' in v, CH_CAP)
    check('B6: CH печатает баннер CHANGER (шагов=%d)' % steps, b'CHANGER' in vid)

    print(f'\nИТОГО: {_passed + _failed} проверок, {_passed} passed, {_failed} failed')
    return 1 if _failed else 0


if __name__ == '__main__':
    sys.exit(main())