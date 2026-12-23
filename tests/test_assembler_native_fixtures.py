# -*- coding: utf-8 -*-
r"""
Нативная сборка реальных CP/M-исходников из ASM_FOR_TEST (2026-12-23).

Фикстуры (локальный каталог ASM_FOR_TEST/, под .gitignore):
  - SEDIT_M80/  — 20 модулей SEDIT (чистый MACRO-80) + 2 .INC;
  - VEDIT_TDL/  — 36 модулей 808-слоя VEDIT (TDL) + 808macro.asm + vconst.asm
                  (+ mac1/mac2/p86macro/z80macro — вне объёма приёмки).

Проверяется assemble(src, cpu_type='i8080') БЕЗ ошибок и падений для каждого
модуля; для VEDIT — с preinclude 808macro.asm + vconst.asm (как в приёмке
CP/M-проекта). Warnings допустимы. Если фикстуры отсутствуют (другая машина)
— тест сообщает пропуск и выходит с кодом 0.

Стиль — standalone (как tests/test_assembler_vedit_tdl.py): check/section, ✅/❌,
exit 1 при провале.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assemble8080 import assemble  # noqa: E402

_passed = 0
_failed = 0

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FIXTURE = os.path.join(_ROOT, 'ASM_FOR_TEST')
_SEDIT_DIR = os.path.join(_FIXTURE, 'SEDIT_M80')
_VEDIT_DIR = os.path.join(_FIXTURE, 'VEDIT_TDL')

# 36 модулей 808-слоя VEDIT (критерий приёмки A)
VEDIT_808 = [
    'vedit-cp.asm', 'vedit-r1.asm', 'vedit-sr.asm', 'vedita1.asm',
    'veditb1.asm', 'veditc0.asm', 'veditc1.asm', 'veditc2.asm',
    'veditc3.asm', 'veditc4.asm', 'veditd1.asm', 'veditf1.asm',
    'veditf2.asm', 'veditg1.asm', 'veditg2.asm', 'veditio.asm',
    'veditm2.asm', 'veditm3.asm', 'vedito1.asm', 'veditp3.asm',
    'veditt3.asm', 'veditv0.asm', 'veditv1.asm', 'veditv2.asm',
    'veditv3.asm', 'veditv4.asm', 'veditw1.asm', 'vedplus.asm',
    'vplusb1.asm', 'vplusc0.asm', 'vpluse1.asm', 'vplusr1.asm',
    'vplusr2.asm', 'vplussr.asm',
]
# Библиотеки, предшествующие модулю (preinclude)
VEDIT_PREINCLUDE = ['808macro.asm', 'vconst.asm']


def check(name, cond):
    global _passed, _failed
    if cond:
        _passed += 1
        print(f'  \u2705 PASS: {name}')
    else:
        _failed += 1
        print(f'  \u274c FAIL: {name}')


def section(title):
    print(f'\n=== {title} ===')


def _read(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()


def test_fixtures_present():
    section('0. Фикстуры ASM_FOR_TEST')
    check('каталог ASM_FOR_TEST существует', os.path.isdir(_FIXTURE))
    check('SEDIT_M80: >= 20 .MAC модулей',
          len([n for n in os.listdir(_SEDIT_DIR) if n.lower().endswith('.mac')]) >= 20
          if os.path.isdir(_SEDIT_DIR) else False)
    missing = [n for n in VEDIT_808 + VEDIT_PREINCLUDE
               if not os.path.isfile(os.path.join(_VEDIT_DIR, n))]
    check('VEDIT_TDL: все 36 модулей + 808macro/vconst на месте', not missing)
    if missing:
        print(f'    отсутствуют: {missing}')


def test_sedit_m80_native():
    section('1. SEDIT (MACRO-80): нативная сборка каждого модуля')
    names = sorted(n for n in os.listdir(_SEDIT_DIR) if n.lower().endswith('.mac'))
    for name in names:
        path = os.path.join(_SEDIT_DIR, name)
        try:
            r = assemble(_read(path), filename=path, cpu_type='i8080')
            ok = r.success and not r.errors
        except Exception as e:  # noqa: BLE001 — фикстура не должна ронять тест
            ok = False
            print(f'    {name}: исключение {type(e).__name__}: {e}')
        check(f'{name} собирается (M80, i8080)', ok)


def test_vedit_tdl_native():
    section('2. VEDIT (TDL): нативная сборка 808-слоя с preinclude')
    pre = ''.join(_read(os.path.join(_VEDIT_DIR, n)) for n in VEDIT_PREINCLUDE)
    for name in VEDIT_808:
        path = os.path.join(_VEDIT_DIR, name)
        src = pre + '\n' + _read(path)
        try:
            r = assemble(src, filename=path, cpu_type='i8080')
            ok = r.success and not r.errors
        except Exception as e:  # noqa: BLE001
            ok = False
            print(f'    {name}: исключение {type(e).__name__}: {e}')
        check(f'{name} собирается (TDL + 808macro/vconst, i8080)', ok)


def main():
    print('=== Нативная сборка фикстур ASM_FOR_TEST (M80 + TDL) ===')
    if not os.path.isdir(_FIXTURE):
        print('\n\u26a0 ASM_FOR_TEST отсутствует — пропуск (локальные фикстуры, '
              'вне git). Создайте каталоги SEDIT_M80/ и VEDIT_TDL/.')
        return 0
    test_fixtures_present()
    if _failed:
        print('\nИТОГО: фикстуры отсутствуют — дальнейшие проверки пропущены')
        return 1
    test_sedit_m80_native()
    test_vedit_tdl_native()
    total = _passed + _failed
    print(f'\nИТОГО: {total} проверок, {_passed} passed, {_failed} failed')
    return 1 if _failed else 0


if __name__ == '__main__':
    sys.exit(main())