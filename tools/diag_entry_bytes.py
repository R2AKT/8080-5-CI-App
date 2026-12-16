# -*- coding: utf-8 -*-
"""Сравнение сырых 32 байт каталожной записи CH и поиск данных CH в обоих образах."""

def find_banner(img, banner=b'CHANGER'):
    offs = []
    i = img.find(banner)
    while i != -1:
        offs.append(i)
        i = img.find(banner, i + 1)
    return offs

def dump_entry(img, off, label):
    e = img[off:off+32]
    print(f"{label} @ {off:04x}: {e.hex(' ')}")
    print(f"   b12(ex)={e[12]:02x} b13(rc)={e[13]:02x} b14(sys)={e[14]:02x} b15(reccnt)={e[15]:02x}")
    print(f"   map b16-31: {list(e[16:32])}")

orig = open(r'images/micro80_cpm.img', 'rb').read()
gen = open(r'artifacts/coordinator/CPM_QUASIDISK_PACKED/cpm_packed.img', 'rb').read()

dump_entry(orig, 0x1800, 'ORIG CH ')
dump_entry(gen, 0x1800, 'GEN  CH ')
print('ORIG banners CHANGER @', [hex(x) for x in find_banner(orig)])
print('GEN  banners CHANGER @', [hex(x) for x in find_banner(gen)])

# где в оригинале данные DUMP / STAT?
for img, label in ((orig, 'ORIG'), (gen, 'GEN')):
    for name in (b'DUMP', b'STAT', b'SYSGEN'):
        o = img.find(name)
        if o != -1:
            # данные рядом: ищем начало файла-программы после каталога
            pass
# поиск данных CH в оригинале: байты сразу после JP 27 02 или строка CHANGER
for img, label in ((orig, 'ORIG'), (gen, 'GEN')):
    for b in find_banner(img):
        ctx = img[b-8:b+24]
        print(f"{label} @ {b:04x}: {ctx.hex(' ')}")