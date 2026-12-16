# -*- coding: utf-8 -*-
"""Диагностика: сравнение раскладки оригинального образа и сгенерированного.
BIOS COMAD: addr = TRACK*0x400 + (SECTOR-1)*0x80; 1 дорожка = 1024 B (8x128).
diskdef 0: bls=2048 (16 секторов = 2 дорожки на блок), dks=253, dir=64, ofs=6.
Ожидание стандартного BDOS: каталог с дорожки 0 (адрес 0x0000), данные с ofs=6 -> 0x1800.
"""
import sys

def scan(path, label):
    img = open(path, 'rb').read()
    print(f"== {label}: {path} ({len(img)} B) ==")
    # каталог: ищем 32-байтные записи с вменяемым именем где угодно
    for off in range(0, min(len(img), 0x8000), 32):
        e = img[off:off+32]
        if e[0] == 0xE5:
            print(f"  {off:04x}: EMPTY(0xE5)")
            continue
        name = e[1:9]
        ext = e[9:12]
        ok = (name[:1].isalpha() and all(32 <= b < 128 for b in name)
              and name.strip() and all(32 <= b < 128 for b in ext) and ext.strip())
        if ok:
            blocks = [b for b in e[15:31] if b]
            print(f"  {off:04x}: {name!r}.{ext!r} ex={e[12]:02x} rc={e[14]:02x} blocks={blocks[:6]}")
    # первые 64 байта (вектор?)
    print("  head:", img[:16].hex(' '))

if __name__ == '__main__':
    scan(r'images/micro80_cpm.img', 'ORIGINAL')
    scan(r'artifacts/coordinator/CPM_QUASIDISK_PACKED/cpm_packed.img', 'GENERATED')