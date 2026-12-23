# -*- coding: utf-8 -*-
r"""
Тесты полной нативной сборки TDL-источников VEDIT в assemble8080 (2026-12-22).

Покрывает 4 доработки по промпту CP/M-проекта:
  1. Guard краша препроцессора: скобочный IF/IFNOT/IFE с пустой/незакрытой
     ветвью (_branches[0] IndexError) — тесты (а) без закрывающей ']',
     (б) пустая ветвь, (в) вложенный '[' в ветви.
  2. Числовые/точечные локальные метки TDL: .0: / .1: / .N: / ..NAME: / .NAME:
     — распознаются как локальные метки (без дистра в глобальные символы).
  3. TDL псевдо-опкоды (не определены в 808macro.asm): 16-битные LD16/LD16$/ST16/
     LES/STES/STDS, %-варианы MOV%ES/CPI%ES/MVI%ES/MVHL%ES, имена модулей VEDIT
     (OUTCHA…CRDOW7) — разбираются без ошибок (no-op + warning допустим).
  4. Промпт-присваивание без пробела (COMMON=\ 'текст') и многострочная строка
     (vedita1.asm:50-63) → SYM EQU 0, строки вопроса поглощены.
Плюс регресс plain-Intel (побайтовая идентичность: ORG/DB/DW/DS/EQU/MACRO/IF).

Стиль — standalone (как tests/test_assembler_m80_tdl.py): check/section, ✅/❌,
exit 1 при провале.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assemble8080 import assemble  # noqa: E402
from assemble8080.objfile import obj_from_asm_result  # noqa: E402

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
    print(f'\n=== {title} ===')


def no_unknown_mnemonic(r):
    """Нет ли ошибок 'Неизвестная мнемоника' в результате сборки."""
    return not any('Неизвестная мнемоника' in e.message for e in r.errors)


# ---------------------------------------------------------------------------
# 1. Guard краша препроцессора (скобочный IF с пустой/незакрытой ветвью)
# ---------------------------------------------------------------------------
def test_bracket_if_guard():
    section('1. Скобочный IF: guard пустых/незакрытых ветвей (без IndexError)')
    # (а) IF X, [ без закрывающей ]
    src_a = "IF X, [\n"
    try:
        r = assemble(src_a, cpu_type='i8080')
        ok = r is not None and not any('index' in str(e.message).lower()
                                       for e in r.errors)
    except Exception as e:  # noqa: BLE001
        ok = False
        print(f'    (исключение: {e})')
    check('(а) IF X, [ без закрывающей ] — нет краша', ok)

    # (б) пустая ветвь IF X, [ \n ] + код после
    src_b = '''        X EQU 1
        IF X, [
        ]
        MVI A,1
        END
'''
    try:
        r = assemble(src_b, cpu_type='i8080')
        ok = r.success and not any('index' in str(e.message).lower()
                                   for e in r.errors)
        bytes_ok = bytes(r.binary) == b'\x3e\x01'
    except Exception as e:  # noqa: BLE001
        ok = False
        bytes_ok = False
        print(f'    (исключение: {e})')
    check('(б) пустая ветвь IF X, [ ] — нет краша', ok)
    check('(б) код после пустой ветви ассемблирован (MVI A,1 = 3E 01)', bytes_ok)

    # (в) вложенный [ в ветви (скобочный литерал в данных)
    src_c = '''        X EQU 1
        IF X, [ DB [0FFH] ] [ DB 2 ]
        END
'''
    try:
        r = assemble(src_c, cpu_type='i8080')
        ok = r.success and not any('index' in str(e.message).lower()
                                   for e in r.errors)
        bytes_ok = bytes(r.binary) == b'\xff'
    except Exception as e:  # noqa: BLE001
        ok = False
        bytes_ok = False
        print(f'    (исключение: {e})')
    check('(в) вложенный [ в ветви — нет краша', ok)
    check('(в) вложенный скобочный литерал DB [0FFH] → FF', bytes_ok)


# ---------------------------------------------------------------------------
# 2. Числовые/точечные локальные метки TDL
# ---------------------------------------------------------------------------
def test_numeric_local_labels():
    section('2. Точечные локальные метки .0: / .1: / ..NAME: / .NAME:')
    src = '''        ORG 0x100
.0:     MVI A,1
.1:     MVI B,2
.2:     MVI C,3
..LOOP: MVI D,4
.NAME:  MVI E,5
        END
'''
    r = assemble(src, cpu_type='i8080')
    check('.N:-метрики: нет ошибок сборки', r.success and not r.errors)
    check('нет "Неизвестная мнемоника: .1:"', no_unknown_mnemonic(r))
    expected = b'\x3e\x01\x06\x02\x0e\x03\x16\x04\x1e\x05'
    check('байты .0:–.NAME: идентичны (MVI A/B/C/D/E)', bytes(r.binary) == expected)
    check('origin == 0x100', r.origin == 0x100)
    # метки локальные — не попадают в exports (глобальные символы)
    check('.0 не в глобальных exports', '.0' not in r.exports)

    # Ссылки .N в JMP/CALL не роняют сборку (best-effort)
    src_ref = '''        ORG 0
        JMP .0
.0:     MVI A,1
        END
'''
    r2 = assemble(src_ref, cpu_type='i8080')
    check('ссылка JMP .0 — без ошибок/краша', r2.success and no_unknown_mnemonic(r2))


# ---------------------------------------------------------------------------
# 3. TDL псевдо-опкоды (no-op + warning, не роняют сборку)
# ---------------------------------------------------------------------------
def test_tdl_pseudo_ops():
    section('3. TDL псевдо-опкоды: LD16/LD16$/ST16/LES/STES/STDS/%-варианы/VEDIT')
    src = '''        ORG 0x100
        MVI A,9
        LD16$ B,CRVTTP
        LD16 H,WINVER
        LES H,EVLGET
        MOV%ES C,M
        CPI%ES CMDGET,EOS
        MVI%ES M,EOF
        STES RIPTR,H
        ST16 WINVER,B
        STDS EVLGET,H
        MVHL%ES
BEGIN:  XTSTACK
        OUTCHA
        PRWORD
        END
'''
    r = assemble(src, cpu_type='i8080')
    check('псевдо-опкоды: нет ошибок сборки', r.success and not r.errors)
    check('нет "Неизвестная мнемоника" (каскад eliminated)', no_unknown_mnemonic(r))
    check('псевдо-опкоды no-op: байты == MVI A,9 (3E 09)',
          bytes(r.binary) == b'\x3e\x09')

    # Имена модулей VEDIT как метки и как цели CALL — по-прежнему работают
    src2 = '''        ORG 0x100
        CALL MAKCPY
MAKCPY: MVI B,7
        JNZ VEDCMD
VEDCMD: RET
        END
'''
    r2 = assemble(src2, cpu_type='i8080')
    check('VEDIT-имена как метки/цели CALL — без ошибок',
          r2.success and not r2.errors and no_unknown_mnemonic(r2))


# ---------------------------------------------------------------------------
# 4. Промпт-присваивание без пробела + многострочная строка
# ---------------------------------------------------------------------------
def test_prompt_no_space_multiline():
    section('4. Промпт COMMON=\\ без пробела + многострочная строка вопроса')
    # (а) без пробела: COMMON=\ 'текст'
    src_a = '''        COMMON=\\ 'prompt text'
        MVI A,1
        END
'''
    r = assemble(src_a, cpu_type='i8080')
    check('COMMON=\\ (без пробела) — без ошибок', r.success and not r.errors)
    check('COMMON == 0 (EQU 0)', r.symbols.get('COMMON') == 0)
    check('код после промпта ассемблирован (MVI A,1 = 3E 01)',
          bytes(r.binary) == b'\x3e\x01')

    # (б) многострочная строка (vedita1.asm:50-63): вопрос до закрывающей кавычки
    src_b = r"""        COMMON=\ '
Full version, Z-80, CRT           (1)
Full version, 8080, Memory mapped (8)
       enter a version number (1 to 12) '
        MVI A,1
        END
"""
    r2 = assemble(src_b, cpu_type='i8080')
    check('многострочный промпт — без ошибок', r2.success and not r2.errors)
    check('многострочный промпт: COMMON == 0', r2.symbols.get('COMMON') == 0)
    check('строки вопроса поглощены (нет "Неизвестная мнемоника: version")',
          no_unknown_mnemonic(r2))
    check('многострочный промпт: код после == MVI A,1 (3E 01)',
          bytes(r2.binary) == b'\x3e\x01')


# ---------------------------------------------------------------------------
# Регресс plain-Intel (побайтовая идентичность) — копия golden из M80/TDL-теста
# ---------------------------------------------------------------------------
def test_plain_intel_regression():
    section('Регресс: plain-Intel (ORG/DB/DW/DS/EQU/MACRO/IF) — golden-байты')
    src = '''        ORG 0x100
TESTM   MACRO
        MVI B,1
        ENDM
        TESTM
        MVI A,5
        ADD B
VAL     EQU 10
        DB VAL
        DW 1234H
        DS 3
        FLAG EQU 1
        IF FLAG
        DB 0FFH
        ELSE
        DB 0EEH
        ENDIF
        END
'''
    r = assemble(src)
    check('plain-модуль собирается', r.success and not r.errors)
    expected = b'\x06\x01\x3e\x05\x80\x0a\x34\x12\x00\x00\x00\xff'
    check('golden-байты идентичны', bytes(r.binary) == expected)
    check('origin == 0x100', r.origin == 0x100)
    check('VAL == 10', r.symbols.get('VAL') == 10)


# ---------------------------------------------------------------------------
# 5. Архитектура раскрытия макросов: .LOCAL, сканер тела, ^ escape, NUL-аргументы
# ---------------------------------------------------------------------------
def test_macro_expansion_arch():
    section('5. Раскрытие макросов: .LOCAL / scan_body / ^ escape / NUL-аргументы')
    # (а) .LOCAL: уникальные метки при каждом раскрытии одного макроса
    src_a = '''
TWO     MACRO
        .LOCAL L1
        NOP
L1:     NOP
        ENDM
        TWO
        TWO
        END
'''
    r = assemble(src_a)
    check('.LOCAL-макрос собирается без ошибок', r.success and not r.errors)
    locs = [k for k in r.symbols if k.upper().startswith('_TWO_L')]
    check('.LOCAL даёт уникальные метки на каждое раскрытие (2 шт)',
          len(locs) == 2)
    check('тело развёрнуто дважды (2×NOP на каждое = 4 байта 0x00)',
          len(bytes(r.binary)) == 4 and bytes(r.binary) == b'\x00\x00\x00\x00')
    # (б) Тело .DEFINE: ']' внутри комментария, непарная кавычка, escape '^'
    src_b = '''
        .DEFINE TSTQ[X] =
        [MVI A,1^; не комментарий
        CALL DSBC'X
        RET]
        TSTQ HDR
        END
'''
    r = assemble(src_b, cpu_type='i8080')
    check('тело с комментарием/кавычкой/^ собирается',
          r.success and no_unknown_mnemonic(r))
    check('escape ^ съеден (MVI A,1 = 3E 01), RET присутствует',
          bytes(r.binary)[:2] == b'\x3e\x01' and b'\xc9' in bytes(r.binary))
    # (в) Аргумент в скобках [MSG] + пропущенный аргумент → NUL ('0')
    src_c = '''
        .DEFINE CLRX[X] = [XRA A
        STA X]
        .DEFINE TWOX[X,Y] = [MVI A,Y
        STA X]
MSG     EQU 200H
        CLRX [MSG]
        TWOX MSG
        END
'''
    r = assemble(src_c, cpu_type='i8080')
    check('вызовы CLRX [MSG] / TWOX MSG собираются',
          r.success and not r.errors)
    expected = b'\xaf\x32\x00\x02\x3e\x00\x32\x00\x02'
    check('байты: скобки аргумента сняты, NUL → MVI A,0',
          bytes(r.binary) == expected)


def test_comment_aware_bracket_if():
    """Секция 6: скобочный IF разбирается с учётом ;-комментариев.

    Регрессия (VEDIT veditv4.asm:745): апостроф в комментарии («; can't»)
    открывал «незакрытую строку» в _split_bracket_branches → закрывающая ']'
    поглощалась как содержимое строки → branches пустел → весь блок
    IF WINDOO, [...] отбрасывался (на линковке — Undefined reference к
    ~75 символам блока).
    """
    section('6. Скобочный IF: ;-комментарии (апостроф/кавычка/скобка)')
    src = r'''
        ORG 0100H
WINDOO EQU 1
        IF WINDOO, [
WINREG: MVI A,1
        ; it can't break
        ; unclosed [ bracket in comment
WIZOOM: MVI A,2
        ]
SWBACK: LXI H,5
        END
'''
    r = assemble(src, cpu_type='i8080')
    check('комментарий с апострофом/скобкой — блок не отброшен '
          '(WINREG/WIZOOM/SWBACK на месте)',
          r.success and not r.errors
          and all(s in r.symbols for s in ('WINREG', 'WIZOOM', 'SWBACK')))
    src2 = r'''
        ORG 0100H
N      EQU 0
        IFNOT N, [
        ;don't
        ;say "hi"
        ;arr[0]
L1:    MVI A,9
        ]
        END
'''
    r2 = assemble(src2, cpu_type='i8080')
    check("варианты ;don't / ;say \"hi\" / ;arr[0] — ветвь жива (L1)",
          r2.success and not r2.errors and 'L1' in r2.symbols)


def test_origin_below_first_org_labels():
    """Секция 7: ORG после кода — метки ниже первого ORG выживают в obj.

    Регрессия: result.origin равнялся адресу первого ORG; если код размещался
    ДО первого ORG (код с адреса 0..N, затем ORG выше), метки с адресами ниже
    origin отбрасывались в obj_from_asm_result (offset = addr - origin < 0).
    Фикс: origin = фактический старт бинарного образа (_base_offset).
    """
    section('7. ORG после блока кода: все метки выживают в obj')
    src = r'''
START:  NOP
        DB 1, 2, 3
DATA:   DW START
        ORG 0400H
HIGH:   NOP
        END
'''
    r = assemble(src, cpu_type='i8080')
    check('assemble: success, origin = фактический старт образа (0)',
          r.success and not r.errors and r.origin == 0)
    obj = obj_from_asm_result(r, 'origin_test.asm')
    check('obj: START/DATA/HIGH все выжили (нет потерь ниже origin)',
          all(s in obj.symbols for s in ('START', 'DATA', 'HIGH')),
          )
    check('obj: смещения согласованы с данными (START=0, HIGH=0x400)',
          obj.symbols.get('START') == 0 and obj.symbols.get('HIGH') == 0x400)
    check('obj: org=0, размер покрывает разрыв до ORG (>= 0x401)',
          obj.org == 0 and obj.size >= 0x401)


def test_comment_not_expanded():
    """Секция 8: макросы/#define НЕ раскрываются внутри ;-комментариев (баг №3)."""
    section('8. Комментарий не раскрывается: макросы/#define в тексте комментария')
    from assemble8080.preprocessor import Preprocessor
    src = '\n'.join([
        '#define MYVAL 7',
        '.DEFINE LOOP[X] =',
        '[DCX B',
        ' MOV A,B',
        ' ORA C',
        ' JNZ X]',
        '; per loop — слово loop в комментарии не должно раскрываться',
        'ORG 0',
        'START:  NOP        ; one loop? — фиктивного тела LOOP здесь нет',
        '        NOP        ; use loop count, MYVAL остаётся словом',
        '        END',
    ])
    pp = Preprocessor()
    out = '\n'.join(t[0] for t in pp.process(src))
    check('комментарии сохранены дословно (per loop / one loop? / MYVAL)',
          'per loop' in out and 'one loop?' in out and 'MYVAL' in out)
    check('нет фиктивного тела LOOP в комментариях (DCX/ORA/JNZ)',
          'DCX' not in out and 'ORA' not in out and 'JNZ' not in out)
    check('#define MYVAL не подставлен в комментарий (слово MYVAL выжило)',
          'MYVAL' in out and '\n7\n' not in out)
    r = assemble(src, cpu_type='i8080')
    check('сквозная сборка commented-источника без ошибок', r.success and not r.errors)
    r2 = assemble("ORG 0\n  DB ';',09H\n  END\n", cpu_type='i8080')
    check('DB ";",09H — кавычки/комментарий не ломают данные',
          r2.success and not r2.errors and bytes(r2.binary) == b'\x3b\x09')





def test_dot_expression():
    """Секция 9: ExpressionParser — одиночная '.' как текущая позиция (баг №4, TDL)."""
    section('9. TDL-выражения: одиночная точка = текущая позиция')
    from assemble8080.assembler import ExpressionParser
    p = ExpressionParser(symbols={'STATWW': 544}, defines={})
    p.pc = 567
    check("parse('. - STATWW') == 23", p.parse('. - STATWW') == 23)
    p.pc = 567
    check("parse('.') == 567", p.parse('.') == 567)
    # '.' внутри чисел и имён не подменяется позицией
    p.pc = 567
    check("parse('3.14') == 314 (точка в числе снята safe-фильтром — существующее поведение, точечное правило не мешает)",
          p.parse('3.14') == 314)
    p.pc = 567
    check("parse('.LOOP + 1') == 1 (имя .LOOP → неизвестный идентификатор = 0)",
          p.parse('.LOOP + 1') == 1)
    # сквозной пример из veditv4: WSTSIZ = . - STATWW
    src = '\n'.join([
        "STATWW:  DS 1",
        "         ORG 0227H",
        "WSTSIZ = . - STATWW",
        "         DS WSTSIZ",
        "         END",
    ])
    r = assemble(src, cpu_type='i8080')
    check('сквозной: WSTSIZ = . - STATWW вычисляется без ошибок',
          r.success and not r.errors)
    size = r.symbols.get('WSTSIZ')
    check(f'WSTSIZ == 0x227 (не 64992 из бага; получено {size})', size == 0x227)


def main():
    test_bracket_if_guard()
    test_numeric_local_labels()
    test_tdl_pseudo_ops()
    test_prompt_no_space_multiline()
    test_plain_intel_regression()
    test_macro_expansion_arch()
    test_comment_aware_bracket_if()
    test_origin_below_first_org_labels()
    test_comment_not_expanded()
    test_dot_expression()
    total = _passed + _failed
    print(f'\nИТОГО: {total} проверок, {_passed} passed, {_failed} failed')
    return 1 if _failed else 0


if __name__ == '__main__':
    sys.exit(main())