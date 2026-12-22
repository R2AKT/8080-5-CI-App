# -*- coding: utf-8 -*-
r"""Тесты dual-format .obj в assemble8080 (2026-12-22).

Канонический формат — JSON (i8080-obj-v1). Классический ASCII-формат —
суперсет Intel HEX-стиля: строки :LLTTAAAA<data…><CC> (CRLF), типы записей:
00 = данные (AAAA = абсолютный адрес первого байта), 01 = EOF,
10 = определение символа (AAAA = адрес, data = ASCII-имя), 11 = внешний символ.
LL = число байтов записи после LL; CC = (-sum(байтов записи)) & 0xFF.
"""
import os
import sys
import json
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assemble8080 import (assemble, obj_from_asm_result, save_obj, load_obj,
                          link, link_from_script)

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


def parse_hex_line(line):
    """Строка классики → байты [LL, TT, A1, A2, data…, CC]."""
    return bytes.fromhex(line[1:].strip())


def main():
    tmp = tempfile.mkdtemp(prefix='obj_dual_')

    # --- Фикстуры: два модуля, собранные реальным ассемблером ---
    src1 = '        ORG 0\nSTART:  DB 1,2,3\n        PUBLIC START\n        END\n'
    src2 = '        ORG 0\nDATA:   DW 0ABH\n        EXTRN START\n        END\n'
    r1 = assemble(src1)
    r2 = assemble(src2)
    check('фикстуры: оба модуля ассемблируются', r1.success and r2.success)
    o1 = obj_from_asm_result(r1, 'm1.asm')
    o2 = obj_from_asm_result(r2, 'm2.asm')

    section('1. JSON — канонический формат (обратная совместимость)')
    p_json = os.path.join(tmp, 'm1.json.obj')
    save_obj(p_json, o1)
    txt = open(p_json, encoding='utf-8').read()
    check('JSON: файл начинается с {', txt.lstrip().startswith('{'))
    check('JSON: содержит версию i8080-obj-v1', 'i8080-obj-v1' in txt)
    o1b = load_obj(p_json)
    check('JSON round-trip: org', o1b.org == o1.org)
    check('JSON round-trip: data', o1b.data == o1.data)
    check('JSON round-trip: symbols', o1b.symbols == o1.symbols)
    check('JSON round-trip: exports/imports',
          o1b.exports == o1.exports and o1b.imports == o1.imports)
    check('JSON round-trip: relocations/data_lines/case_sensitive',
          o1b.relocations == o1.relocations
          and o1b.data_lines == o1.data_lines
          and o1b.case_sensitive == o1.case_sensitive)
    check('JSON round-trip: name/source', o1b.name == o1.name and o1b.source == o1.source)

    section('2. Классический формат — структура записи')
    p_cls = os.path.join(tmp, 'm1c.obj')
    save_obj(p_cls, o1, fmt='classic')
    ctxt = open(p_cls, encoding='ascii').read()
    lines = [l for l in ctxt.splitlines() if l.strip()]
    check('Classic: все строки начинаются с :', all(l.startswith(':') for l in lines))
    check('Classic: LL = длина записи после LL',
          all(len(parse_hex_line(l)) - 2 == parse_hex_line(l)[0] for l in lines))
    check('Classic: checksum всех строк валиден',
          all(sum(parse_hex_line(l)) & 0xFF == 0 for l in lines))
    data_recs, sym_recs, ext_recs = [], [], []
    eof_seen = False
    for l in lines:
        b = parse_hex_line(l)
        t = b[1]
        if t == 0x00:
            data_recs.append(((b[2] << 8) | b[3], b[4:-1]))
        elif t == 0x01:
            eof_seen = True
        elif t == 0x10:
            sym_recs.append(((b[2] << 8) | b[3], bytes(b[4:-1]).decode('ascii')))
        elif t == 0x11:
            ext_recs.append(bytes(b[4:-1]).decode('ascii'))
        else:
            check(f'Classic: неизвестный тип записи {t:02X}', False)
    check('Classic: конкатенация type-00 == data модуля',
          b''.join(d for _, d in sorted(data_recs)) == o1.data)
    check('Classic: адреса type-00 начинаются с org',
          data_recs and sorted(a for a, _ in data_recs)[0] == o1.org)
    check('Classic: есть запись EOF (type 01)', eof_seen)
    check('Classic: символ START записан (type 10)',
          any(n == 'START' for _, n in sym_recs))
    check('Classic: адрес символа START == org+offset',
          any(a == o1.org + o1.symbols['START'] and n == 'START' for a, n in sym_recs))
    check('Classic: у модуля без EXTRN нет type-11', ext_recs == [])

    section('3. Классический формат — round-trip и идемпотентность')
    p2 = os.path.join(tmp, 'm2c.obj')
    save_obj(p2, o2, fmt='classic')
    o2b = load_obj(p2)
    check('Classic round-trip: org', o2b.org == o2.org)
    check('Classic round-trip: data', o2b.data == o2.data)
    check('Classic round-trip: symbols', o2b.symbols == o2.symbols)
    check('Classic round-trip: imports', sorted(o2b.imports) == sorted(o2.imports))
    check('Classic round-trip: DATA в exports', 'DATA' in o2b.exports)
    p2b = os.path.join(tmp, 'm2c2.obj')
    save_obj(p2b, o2b, fmt='classic')
    check('Classic: повторная запись идемпотентна',
          open(p2b, encoding='ascii').read() == open(p2, encoding='ascii').read())
    p1c = os.path.join(tmp, 'm1c2.obj')
    save_obj(p1c, load_obj(p_cls), fmt='classic')
    check('Classic: load→save идентичен исходной классике',
          open(p1c, encoding='ascii').read() == ctxt)

    section('4. End-to-end: линковка классических объектов')
    o1c = load_obj(p_cls)
    res = link([o1c, o2b], origin=0x100, size=0x1000, fill=0x00, trim=True)
    check('Link из классики: success без ошибок', res.success and not res.errors)
    check('Link из классики: COM-байты без хвоста',
          len(res.binary) == 0x105 and bytes(res.binary)[0x100:0x105] == b'\x01\x02\x03\xab\x00')
    check('Link из классики: START=0x100, DATA=0x103',
          res.symbols.get('START') == 0x100 and res.symbols.get('DATA') == 0x103)

    out_bin = os.path.join(tmp, 'out.bin')
    out_map = os.path.join(tmp, 'out.map')
    lnk = os.path.join(tmp, 'test.lnk')
    with open(lnk, 'w', encoding='utf-8') as f:
        f.write(f'INPUT {p_cls} {p2}\n'
                f'OUTPUT {out_bin}\n'
                f'MAP {out_map}\n'
                f'ORIGIN 0x0100\n'
                f'SIZE 0x1000\n'
                f'FILL 0x00\n'
                f'COMFILE\n')
    lr = link_from_script(lnk)
    check('link_from_script с классикой: success', lr.success and not lr.errors)
    check('link_from_script: байты выхода верны',
          open(out_bin, 'rb').read()[0x100:0x105] == b'\x01\x02\x03\xab\x00')
    check('link_from_script: MAP записан и непустой', os.path.getsize(out_map) > 0)

    section('5. Ошибки')
    p_bad = os.path.join(tmp, 'bad.obj')
    with open(p_bad, 'w', encoding='utf-8') as f:
        f.write('hello world\nnot hex at all\n')
    try:
        load_obj(p_bad)
        check('Мусорный файл → ValueError', False)
    except ValueError:
        check('Мусорный файл → ValueError', True)

    p_ver = os.path.join(tmp, 'ver.obj')
    with open(p_ver, 'w', encoding='utf-8') as f:
        json.dump({'format': 'i8080-obj-v0', 'data': ''}, f)
    try:
        load_obj(p_ver)
        check('JSON неверной версии → ValueError', False)
    except ValueError:
        check('JSON неверной версии → ValueError', True)

    try:
        save_obj(os.path.join(tmp, 'x.obj'), o1, fmt='xml')
        check('Неизвестный fmt → ValueError', False)
    except ValueError:
        check('Неизвестный fmt → ValueError', True)

    print(f'\nИТОГО: {_passed + _failed} проверок, {_passed} passed, {_failed} failed')
    return 1 if _failed else 0


if __name__ == '__main__':
    sys.exit(main())