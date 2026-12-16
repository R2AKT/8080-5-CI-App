# -*- coding: utf-8 -*-
"""Проверка: где в оригинале реально лежат данные программ и что в каталоге."""
orig = open(r'images/micro80_cpm.img', 'rb').read()

def show(off, n=48, label=''):
    print(f"{label} {off:04x}: {orig[off:off+n].hex(' ')}")
    ascii_ = ''.join(chr(b) if 32 <= b < 127 else '.' for b in orig[off:off+n])
    print(f"        |{ascii_}|")

# блок 0 (0x2000), блок 1 (0x2800), блок 2 (0x3000), блок 3 (0x3800), блок 4 (0x4000)
for b in range(0, 6):
    show(0x2000 + b * 2048, 64, f'ORIG blk{b}:')

# все каталожные записи оригинала целиком
print('\n=== ORIG catalog entries ===')
for off in range(0x1800, 0x2000, 32):
    e = orig[off:off+32]
    if e[0] == 0xE5:
        break
    print(f"{off:04x}: name={e[1:12]!r} ex={e[12]:02x} rc13={e[13]:02x} sys={e[14]:02x} reccnt={e[15]:02x} map={[x for x in e[16:32]]}")