# -*- coding: utf-8 -*-
r"""Тесты приёма OMF-80 lite .obj в assemble8080 (2026-12-22).

Формат (наша подмножество-спека, семейство Intel OMF-80):
  запись = [type 1B][len 2B LE][data len байт][chk 1B],
  chk = (-(type + len_lo + len_hi + sum(data))) & 0xFF.
  Типы: A0/A1 LEDATA (data = [offset 2B LE][payload]), 90/91 PUBDEF
  (data = [offset 2B LE][ASCII-имя]), 8C EXTDEF (data = ASCII-имя),
  8A/8B MODEND (терминатор, пустые данные); COMENT/SEGDEF/GRPDEF/FIXUPP/
  COMDEF/COMDAT при чтении пропускаются; неизвестный тип — пропускается.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assemble8080 import assemble, obj_from_asm_result, save_obj, load_obj, link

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


def omf_rec(rtype, data):
    """Собрать запись OMF: [type][len LE][data][chk]."""
    body = bytes([rtype]) + len(data).to_bytes(2, 'little') + data
    chk = (-sum(body)) & 0xFF
    return body + bytes([chk])


def parse_omf(raw):
    """Разобрать файл OMF на список (type, data); бросает ValueError при ошибке."""
    recs = []
    i = 0
    while i < len(raw):
        if i + 4 > len(raw):
            raise ValueError(f'OMF: обрезан заголовок записи на {i}')
        rtype = raw[i]
        ln = raw[i + 1] | (raw[i + 2] << 8)
        if i + 3 + ln + 1 > len(raw):
            raise ValueError(f'OMF: обрезан datos записи type {rtype:02X} на {i}')
        data = raw[i + 3:i + 3 + ln]
        chk = raw[i + 3 + ln]
        if (rtype + (ln & 0xFF) + (ln >> 8) + sum(data) + chk) & 0xFF != 0:
            raise ValueError(f'OMF: битая контрольная сумма записи type {rtype:02X}')
        recs.append((rtype, data))
        i += 3 + ln + 1
    return recs


def main():
    tmp = tempfile.mkdtemp(prefix='omf80_')

    # --- Фикстуры: два модуля через реальный ассемблер ---
    src1 = '        ORG 0\nSTART:  DB 1,2,3\n        PUBLIC START\n        END\n'
    src2 = '        ORG 0\nDATA:   DW 0ABH\n        EXTRN START\n        END\n'
    r1 = assemble(src1)
    r2 = assemble(src2)
    check('фикстуры: оба модуля ассемблируются', r1.success and r2.success)
    o1 = obj_from_asm_result(r1, 'm1.asm')
    o2 = obj_from_asm_result(r2, 'm2.asm')

    section('1. Структура записей OMF-80 lite')
    p_omf = os.path.join(tmp, 'm1.omf')
    save_obj(p_omf, o1, fmt='omf80')
    raw = open(p_omf, 'rb').read()
    check('OMF: файл бинарный (не начинается с { или :)',
          raw[:1] not in (b'{', b':'))
    recs = parse_omf(raw)  # бросит ValueError при битом chk/len
    check('OMF: все записи разобрались (chk/len валидны)', len(recs) > 0)
    check('OMF: последняя запись — MODEND (8A/8B)',
          recs and recs[-1][0] in (0x8A, 0x8B))
    check('OMF: MODEND с пустыми данными', recs and recs[-1][1] == b'')
    led = [(d[0] | (d[1] << 8), d[2:]) for t, d in recs if t in (0xA0, 0xA1)]
    check('OMF: LEDATA-конкатенация == data модуля',
          b''.join(p for _, p in sorted(led)) == o1.data)
    check('OMF: адреса LEDATA начинаются с org',
          led and sorted(a for a, _ in led)[0] == o1.org)
    pubs = [(d[0] | (d[1] << 8), d[2:].decode('ascii')) for t, d in recs
            if t in (0x90, 0x91)]
    check('OMF: символ START записан в PUBDEF', any(n == 'START' for _, n in pubs))
    check('OMF: адрес PUBDEF START == org+offset',
          any(a == o1.org + o1.symbols['START'] and n == 'START' for a, n in pubs))
    exts = [d.decode('ascii') for t, d in recs if t == 0x8C]
    check('OMF: у модуля без EXTRN нет EXTDEF', exts == [])

    section('2. Round-trip и идемпотентность')
    p2 = os.path.join(tmp, 'm2.omf')
    save_obj(p2, o2, fmt='omf80')
    o2b = load_obj(p2)
    check('OMF round-trip: org', o2b.org == o2.org)
    check('OMF round-trip: data', o2b.data == o2.data)
    check('OMF round-trip: symbols', o2b.symbols == o2.symbols)
    check('OMF round-trip: imports', sorted(o2b.imports) == sorted(o2.imports))
    check('OMF round-trip: DATA в exports', 'DATA' in o2b.exports)
    p2b = os.path.join(tmp, 'm2b.omf')
    save_obj(p2b, o2b, fmt='omf80')
    check('OMF: повторная запись идемпотентна',
          open(p2b, 'rb').read() == open(p2, 'rb').read())
    p1b = os.path.join(tmp, 'm1b.omf')
    save_obj(p1b, load_obj(p_omf), fmt='omf80')
    check('OMF: load→save идентичен исходному OMF',
          open(p1b, 'rb').read() == raw)

    section('3. Терпимость и линковка')
    # Вставка неизвестного типа записи в середину не должна ломать загрузку
    mixed = (omf_rec(0xA0, (0).to_bytes(2, 'little') + b'\x11\x22')
             + omf_rec(0x55, b'\xde\xad')          # неизвестный тип — пропуск
             + omf_rec(0x90, (0).to_bytes(2, 'little') + b'MIXED')
             + omf_rec(0x8B, b''))
    p_mix = os.path.join(tmp, 'mix.omf')
    with open(p_mix, 'wb') as f:
        f.write(mixed)
    om = load_obj(p_mix)
    check('OMF: неизвестный тип пропускается', om.data == b'\x11\x22')
    check('OMF: символ из PUBDEF прочитан после пропуска', om.symbols.get('MIXED') == 0)

    res = link([load_obj(p_omf), o2b], origin=0x100, size=0x1000, fill=0x00, trim=True)
    check('Link из OMF: success без ошибок', res.success and not res.errors)
    check('Link из OMF: COM-байты без хвоста',
          len(res.binary) == 0x105 and bytes(res.binary)[0x100:0x105] == b'\x01\x02\x03\xab\x00')
    check('Link из OMF: START=0x100, DATA=0x103',
          res.symbols.get('START') == 0x100 and res.symbols.get('DATA') == 0x103)

    section('4. Ошибки')
    p_nomod = os.path.join(tmp, 'nomod.omf')
    with open(p_nomod, 'wb') as f:
        f.write(omf_rec(0xA0, (0).to_bytes(2, 'little') + b'\x01'))
    try:
        load_obj(p_nomod)
        check('OMF без MODEND → ValueError', False)
    except ValueError:
        check('OMF без MODEND → ValueError', True)

    p_bchk = os.path.join(tmp, 'bchk.omf')
    with open(p_bchk, 'wb') as f:
        f.write(omf_rec(0xA0, (0).to_bytes(2, 'little') + b'\x01')[:-1] + b'\x00'
                + omf_rec(0x8B, b''))
    try:
        load_obj(p_bchk)
        check('OMF с битым chk → ValueError', False)
    except ValueError:
        check('OMF с битым chk → ValueError', True)

    p_empty = os.path.join(tmp, 'empty.omf')
    open(p_empty, 'wb').close()
    try:
        load_obj(p_empty)
        check('Пустой OMF-файл → ValueError', False)
    except ValueError:
        check('Пустой OMF-файл → ValueError', True)

    try:
        save_obj(os.path.join(tmp, 'x.omf'), o1, fmt='xml')
        check('Неизвестный fmt → ValueError', False)
    except ValueError:
        check('Неизвестный fmt → ValueError', True)

    print(f'\nИТОГО: {_passed + _failed} проверок, {_passed} passed, {_failed} failed')
    return 1 if _failed else 0


if __name__ == '__main__':
    sys.exit(main())