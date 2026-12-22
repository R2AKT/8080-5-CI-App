# -*- coding: utf-8 -*-
r"""
Тесты нативной поддержки MACRO-80 (M80) и TDL в assemble8080 (2026-12-21).

Покрывает 11 пробелов:
  1. EXTRN sym[:type] как EXTERN (суффикс :type отбрасывается)
  2. CSEG/DSEG/BSEG — плоские сегменты
  3. PAGE/.PAGE — no-op
  4. .PABS/.PHEX/.I8080/.LADDR/.SALL (TDL-директивы)
  5. .OPSYN a,b — алиасы директив
  6. .DEFINE NAME[арг] = тело — TDL-макросы (имена с % и $, многострочные тела)
  7. Скобочные условные блоки IF/IFNOT/.IFE cond, [ .. ] [ .. ]
  8. Операторы M80/TDL в IF (EQ NE LE GE LT GT AND OR NOT MOD SHL SHR, бинарный !)
  9. Промпты-присваивания SYM =\ 'текст' → SYM EQU 0
 10. Скобочные литералы [expr]/[CR]/[LF] в DB/DW/DS/DC + DSW/DC/DCS
 11. Линковщик COM: trim fill-хвоста (COMFILE / trim=True)
Плюс регресс plain-Intel (побайтовая идентичность: ORG/DB/DW/DS/EQU/MACRO/IF).

Стиль — standalone (как tests/test_assembler_gaps.py): print/check, exit 1 при провале.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assemble8080 import (  # noqa: E402
    assemble, obj_from_asm_result, save_obj, link, link_from_script,
    parse_link_script,
)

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


# ---------------------------------------------------------------------------
# 1. EXTRN sym[:type]
# ---------------------------------------------------------------------------
def test_extrn():
    section('1. EXTRN sym[:type] как EXTERN')
    src = '''
        ORG 0x100
        EXTRN BMDATEND:BYTE, FILUSR:WORD   ; end-of-DSEG marker (SEHELP)
        PUBLIC INSMODE
START:  MVI A,0
        LDA BMDATEND
        LDA FILUSR
        END
'''
    r = assemble(src)
    check('EXTRN-модуль собирается без ошибок', r.success and not r.errors)
    errs = [e.message for e in r.errors]
    check('нет "Неизвестная мнемоника: BMDATEND"',
          not any('BMDATEND' in m for m in errs))
    check('символ BMDATEND существует', 'BMDATEND' in r.symbols)
    check('символ FILUSR существует', 'FILUSR' in r.symbols)
    check('imports содержит BMDATEND (без :type)', 'BMDATEND' in r.imports)
    check('imports содержит FILUSR (без :type)', 'FILUSR' in r.imports)
    check('exports содержит INSMODE', 'INSMODE' in r.exports)
    check('origin == 0x100', r.origin == 0x100)


# ---------------------------------------------------------------------------
# 2. CSEG/DSEG/BSEG
# ---------------------------------------------------------------------------
def test_segments():
    section('2. CSEG/DSEG/BSEG — плоские сегменты')
    src = '''
        ORG 0x100
        CSEG
        MVI A,5
        DSEG
        DB 11H
        BSEG
        DB 22H
        END
'''
    r = assemble(src)
    check('CSEG/DSEG/BSEG-модуль собирается', r.success and not r.errors)
    check('байты плоские: 3E 05 11 22', bytes(r.binary) == b'\x3e\x05\x11\x22')
    check('origin == 0x100', r.origin == 0x100)


# ---------------------------------------------------------------------------
# 3. PAGE/.PAGE
# ---------------------------------------------------------------------------
def test_page():
    section('3. PAGE/.PAGE — no-op')
    src = '''
        ORG 0
        PAGE
        DB 1
        .PAGE
        DB 2
        END
'''
    r = assemble(src)
    check('PAGE-модуль собирается', r.success and not r.errors)
    check('байты: 01 02 (PAGE не влияет)', bytes(r.binary) == b'\x01\x02')


# ---------------------------------------------------------------------------
# 4. .PABS/.PHEX/.I8080/.LADDR/.SALL
# ---------------------------------------------------------------------------
def test_tdl_noop():
    section('4. .PABS/.PHEX/.I8080/.LADDR/.SALL')
    src = '''
        .PABS
        .PHEX
        .I8080
        .LADDR
        .SALL
        ORG 0x100
        MVI A,1
        END
'''
    r = assemble(src)
    check('TDL-директивы принимаются', r.success and not r.errors)
    check('байты: 3E 01', bytes(r.binary) == b'\x3e\x01')
    check('origin == 0x100', r.origin == 0x100)


# ---------------------------------------------------------------------------
# 5. .OPSYN
# ---------------------------------------------------------------------------
def test_opsyn():
    section('5. .OPSYN a,b — алиасы директив')
    src = '''
        .OPSYN .LOC,ORG
        .OPSYN .BYTE,DB
        .OPSYN .BLKB,DS
        .LOC 0x200
        .BYTE 42
        .BLKB 4
        END
'''
    r = assemble(src)
    check('.OPSYN-модуль собирается', r.success and not r.errors)
    check('origin == 0x200 (.LOC → ORG)', r.origin == 0x200)
    check('байты: 2A 00 00 00 00 (.BYTE→DB, .BLKB→DS)',
          bytes(r.binary) == b'\x2a\x00\x00\x00\x00')


# ---------------------------------------------------------------------------
# 6. .DEFINE
# ---------------------------------------------------------------------------
def test_define():
    section('6. .DEFINE NAME[арг] = тело (TDL-макросы)')
    src = '''
        .DEFINE JRZ[X] =
        [JZ X]
        .DEFINE MVIB$[N] = [MVI B,N]
        .DEFINE ADD%A = [MVI A,3]
        ORG 0x100
        JRZ TARGET
        MVIB$ 5
        ADD%A
TARGET: NOP
        END
'''
    r = assemble(src)
    check('.DEFINE-модуль собирается', r.success and not r.errors)
    errs = [e.message for e in r.errors]
    check('нет ошибок про неизвестные мнемоники',
          not any('Неизвестная' in m for m in errs))
    # JRZ TARGET → JZ TARGET = CA 07 01 (JZ=0xCA, TARGET = 0x107); MVIB$ 5 → 06 05; ADD%A → 3E 03; NOP → 00
    expected = b'\xca\x07\x01\x06\x05\x3e\x03\x00'
    check('раскрытие макросов: CA 07 01 06 05 3E 03 00',
          bytes(r.binary) == expected)
    check('origin == 0x100', r.origin == 0x100)


# ---------------------------------------------------------------------------
# 7. Скобочные условные блоки
# ---------------------------------------------------------------------------
def test_bracket_if():
    section('7. Скобочные IF/IFNOT/.IFE cond, [ .. ] [ .. ]')
    src = '''
        ORG 0
        FLAG EQU 1
        IF FLAG, [ DB 11H ] [ DB 22H ]
        IFNOT FLAG, [ DB 33H ] [ DB 44H ]
        .IFE FLAG, [ DB 55H ] [ DB 66H ]
        IF FLAG, [ IF FLAG, [ DB 77H ] [ DB 88H ] ] [ DB 99H ]
        END
'''
    r = assemble(src)
    check('скобочные IF-модуль собирается', r.success and not r.errors)
    check('выбор ветвей: 11 44 55 77', bytes(r.binary) == b'\x11\x44\x55\x77')


# ---------------------------------------------------------------------------
# 8. Операторы M80/TDL в IF
# ---------------------------------------------------------------------------
def test_if_operators():
    section('8. Операторы M80/TDL в IF-условиях')
    src = '''
        ORG 0
        MODE EQU 2
        IF MODE GT 1, [ DB 0AAH ] [ DB 0BBH ]
        IF MODE AND 1, [ DB 0CCH ] [ DB 0DDH ]
        IF NOT MODE, [ DB 0EEH ] [ DB 0FFH ]
        IF MODE!1, [ DB 12H ] [ DB 34H ]
        END
'''
    r = assemble(src)
    check('модуль с операторами собирается', r.success and not r.errors)
    # GT: 2>1 → AA; AND: 2&&1 (оба ненулевые → истина, C-семантика) → CC;
    # NOT: !2 → ложь → FF; бинарный ! (OR): 2||1 → истина → 12
    check('ветви операторов: AA CC FF 12', bytes(r.binary) == b'\xaa\xcc\xff\x12')


# ---------------------------------------------------------------------------
# 9. Промпты-присваивания
# ---------------------------------------------------------------------------
def test_prompt_assign():
    section('9. Промпты SYM =\\ \'текст\' → SYM EQU 0')
    src = '''
        ORG 0
        VERSION =\\ 'Enter version'
        DB VERSION
        IF VERSION, [ DB 99H ] [ DB 88H ]
        END
'''
    r = assemble(src)
    check('модуль с промптом собирается', r.success and not r.errors)
    check('VERSION == 0', r.symbols.get('VERSION') == 0)
    check('байты: 00 88 (промпт → 0, ветви по умолчанию)',
          bytes(r.binary) == b'\x00\x88')


# ---------------------------------------------------------------------------
# 10. Скобочные литералы в данных + DSW/DC/DCS
# ---------------------------------------------------------------------------
def test_bracket_literals():
    section('10. Скобочные литералы [expr] + DSW/DC/DCS')
    src = '''
        ORG 0
        DB [00]
        DW [12H]
        DC 'Page #',[CR],[LF],[00]
        DSW 3
        END
'''
    r = assemble(src)
    check('модуль со скобочными литералами собирается', r.success and not r.errors)
    expected = (b'\x00'                      # DB [00]
                + b'\x12\x00'                # DW [12H]
                + b'Page #'                  # DC 'Page #'
                + b'\x0d\x0a\x00'            # DC [CR],[LF],[00]
                + b'\x00' * 6)               # DSW 3 → 6 байт
    check('байты DB/DW/DC/DSW верны', bytes(r.binary) == expected)
    check('размер == 18', len(r.binary) == 18)


# ---------------------------------------------------------------------------
# 11. Линковщик COM: trim fill-хвоста
# ---------------------------------------------------------------------------
def test_linker_com_trim():
    section('11. Линковщик COM: trim fill-хвоста')
    m1 = assemble('        ORG 0\nSTART:  DB 1,2,3\n        END\n')
    m2 = assemble('        ORG 0\nDATA:   DW 0ABH\n        END\n')
    o1 = obj_from_asm_result(m1, 'm1')
    o2 = obj_from_asm_result(m2, 'm2')

    # trim=True: размер = origin + сумма данных (без хвоста fill)
    res_trim = link([o1, o2], origin=0x100, size=0x10000, fill=0xFF, trim=True)
    check('trim-линковка успешна', res_trim.success)
    check('размер == 0x105 (origin+3+2)', res_trim.size == 0x105)
    check('данные на месте', res_trim.binary[0x100:0x105] == b'\x01\x02\x03\xab\x00')
    check('нет fill-хвоста', len(res_trim.binary) == res_trim.size and res_trim.size < 0x10000)

    # Регресс: default trim=False — старое поведение (раздувание до SIZE)
    res_def = link([o1, o2], origin=0x100, fill=0xFF)
    check('default: размер == SIZE (0x10000)', res_def.size == 0x10000)
    check('default: хвост заполнен fill', res_def.binary[-1] == 0xFF)

    # parse_link_script: COMFILE → trim
    cfg = parse_link_script('INPUT a.obj b.obj\nOUTPUT out.com\nORIGIN 0x100\nCOMFILE\n')
    check('parse_link_script: COMFILE → trim=True', cfg.get('trim') is True)
    cfg2 = parse_link_script('INPUT a.obj\nOUTPUT out.bin\n')
    check('parse_link_script: без COMFILE → trim=False', cfg2.get('trim') is False)

    # End-to-end: .lnk с COMFILE → файл без хвоста + MAP
    with tempfile.TemporaryDirectory() as td:
        save_obj(os.path.join(td, 'm1.obj'), o1)
        save_obj(os.path.join(td, 'm2.obj'), o2)
        lnk_path = os.path.join(td, 'test.lnk')
        with open(lnk_path, 'w', encoding='utf-8') as f:
            f.write('INPUT m1.obj m2.obj\nOUTPUT out.com\nMAP out.map\n'
                    'ORIGIN 0x100\nSIZE 0x10000\nFILL 0x00\nCOMFILE\n')
        res = link_from_script(lnk_path)
        check('link_from_script COMFILE успешен', res.success)
        check('выходной .COM == 0x105 байт', len(res.binary) == 0x105)
        out_path = os.path.join(td, 'out.com')
        map_path = os.path.join(td, 'out.map')
        check('.COM записан', os.path.exists(out_path))
        check('.COM на диске == 0x105 байт',
              os.path.exists(out_path) and os.path.getsize(out_path) == 0x105)
        check('MAP записан и непустой',
              os.path.exists(map_path) and os.path.getsize(map_path) > 0)


# ---------------------------------------------------------------------------
# Регресс plain-Intel (побайтовая идентичность)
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


def main():
    test_extrn()
    test_segments()
    test_page()
    test_tdl_noop()
    test_opsyn()
    test_define()
    test_bracket_if()
    test_if_operators()
    test_prompt_assign()
    test_bracket_literals()
    test_linker_com_trim()
    test_plain_intel_regression()
    total = _passed + _failed
    print(f'\nИТОГО: {total} проверок, { _passed } passed, { _failed } failed')
    return 1 if _failed else 0


if __name__ == '__main__':
    sys.exit(main())