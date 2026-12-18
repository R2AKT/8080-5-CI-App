# -*- coding: utf-8 -*-
"""build_quasidisk.py — чистая пересборка 64КБ образа квазидиска (без дублей блоков).
Layout: вектор@0 (JP DA00); система CCP@C400/BDOS@CC00/BIOS@DA00/TERM@F500;
каталог@1800 (запись 32 Б по BDOS src/bdos/bdos.asm: b0=user(0/E5), b1-8=имя, b9-11=ext,
b12=ex(extent), b13=байтов в последней записи (0=полная), b14=системное(0),
b15=число записей 128Б, b16-31=карта блоков al0..al15, ЗНАЧЕНИЯ 1-ОСНОВАННЫЕ, 0=«не аллок»).
BIOS COMAD: addr = TRACK*0x400+(SECTOR-1)*0x80, дорожка=1024Б (8x128), ofs=6 →
каталог (записи 0-15) = 0x1800-0x1FFF, блок с картой-номером N = 0x2000+(N-1)*2048.
данные файлов — последовательные 2048-Б блоки от 2000 (регион 2000-C3FF ~41КБ), без дублей.
Приоритет: исходным файлам образа с GitHub (CH/DUMP/ROMDISK/PWRETOOL), затем остальные.
Отчёт: состав + не вошедшие. Тест: структура + headless-загрузка.
"""
import json, sys, hashlib
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root(); REF = ROOT/'_ref_micro80'/'github'; CI = ROOT
OUT = ROOT/'artifacts'/'coordinator'/'CPM_QUASIDISK_PACKED'; OUT.mkdir(parents=True, exist_ok=True)
CAT = 0x1800; DATA0 = 0x2000; BLK = 2048; CCP = 0xC400

# Приоритет: исходные файлы образа (максим), затем остальные утилиты CP/M
PROGS = [
    ("CH","COM","ch.com"), ("DUMP","COM","dump.com"), ("ROMDISK","COM","romdisk.com"),
    ("PWRETOOL","COM","pwretool.com"),
    ("STAT","COM","stat.com"), ("PIP","COM","pip.com"), ("ED","COM","ed.com"),
    ("SUBMIT","COM","submit.com"), ("LOAD","COM","load.com"), ("ASM","COM","asm.com"),
    ("DDT","COM","ddt.com"), ("SYSGEN","COM","sysgen.com"), ("BASIC","COM","BASIC.COM"),
]
SYS = [("ccp",0xC400),("bdos",0xCC00),("bios",0xDA00),("term",0xF500)]

img = bytearray(65536)
def put(a, d): img[a:a+len(d)] = d

# Вектор + система
put(0x0000, bytes([0xC3,0x00,0xDA]))                       # JP DA00
for name, addr in SYS:
    p = REF/'bin'/f"{name}.bin"
    if p.exists(): put(addr, p.read_bytes())

def entry(name8, ext, blocks, rc=0, rc13=0):
    """Каталожная запись 32 Б по формату BDOS (src/bdos/bdos.asm):
    b12=ex, b13=байтов в последней записи, b14=системное, b15=число записей 128Б,
    b16-31=карта блоков (значения 1-основанные: 0 означает «блок не аллокирован»)."""
    e = bytearray(32); e[0] = 0x00
    e[1:9] = name8.ljust(8)[:8].encode('ascii')
    e[9:12] = ext.ljust(3)[:3].encode('ascii')
    e[12] = 0x00               # extent
    e[13] = rc13 & 0xFF        # байтов в последней записи (0 = полная запись 128 Б)
    e[14] = 0x00               # системное поле (контрольная сумма, не используется)
    e[15] = rc & 0xFF          # число 128-байтовых записей файла
    for k, b in enumerate(blocks[:16]): e[16+k] = b & 0xFF
    return bytes(e)

# Пакующая аллокация: последовательные блоки от DATA0, без дублей.
# Номера блоков в карте 1-основанные (0 = «не аллокирован» для BDOS):
# физический блок k лежит по адресу DATA0 + k*BLK и имеет номер карты k+1.
next_block = 1
added, not_fit = [], []
cat_slot = 0
for (name8, ext, src) in PROGS:
    p = REF/'com'/src
    if not p.exists():
        not_fit.append((name8, "нет файла "+src)); continue
    blob = p.read_bytes()
    nblocks = (len(blob)+BLK-1)//BLK
    blocks = []
    for k in range(nblocks):
        b = next_block + k
        addr = DATA0 + (b-1)*BLK
        if addr + BLK > CCP:
            break
        blocks.append(b)
    if len(blocks) < nblocks:
        not_fit.append((name8, f"нет места: нужно {nblocks} блк, влезло {len(blocks)}")); continue
    # запись данных
    for k, b in enumerate(blocks):
        off = DATA0 + (b-1)*BLK
        chunk = blob[k*BLK:(k+1)*BLK]
        put(off, chunk)
    next_block += len(blocks)
    if cat_slot < 64:
        put(CAT+cat_slot*32, entry(name8, ext, blocks,
            rc=(len(blob)+127)//128 & 0xFF, rc13=(len(blob) % 128) & 0xFF))
        cat_slot += 1
    added.append((name8, ext, len(blob), blocks))

# Пустые слоты каталога (cat_slot..63): маркер 0xE5 в первом байте (стандарт CP/M 2.2),
# чтобы DIR CCP остановился после последней занятой записи. Без маркера CCP печатает
# все 64 слота (пустые записи с разделителем « : » в хвосте вывода).
for i in range(cat_slot, 64):
    img[CAT + i*32] = 0xE5

print("=== СОСТАВ ОБРАЗА (каталог) ===")
for (n,x,sz,bl) in added:
    print(f"  {n}.{x}  {sz} Б  блоки {bl[0]}..{bl[-1]} ({len(bl)} блк)")
print("\n=== НЕ VOШЛО (превышение 64КБ) ===")
for (n,w) in not_fit: print(f"  {n}: {w}")

# === ТЕСТ ===
tests = []
def chk(name, ok, detail=""):
    tests.append({"check":name,"pass":bool(ok),"detail":detail})
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}"+(f" — {detail}" if detail else ""))

chk("образ ровно 64КБ", len(img)==65536, f"{len(img)} Б")
chk("вектор JP DA00", img[0]==0xC3 and img[1]==0x00 and img[2]==0xDA)
chk("система размещена (CCP/BDOS/BIOS/TERM)", all(any(img[a:a+256]) for a in (0xC400,0xCC00,0xDA00,0xF500)))
chk("исходные файлы с GitHub приоритетно включены",
    all(any(n==a[0] for a in added) for n in ("CH","DUMP","ROMDISK","PWRETOOL")))
# целостность FS: нет дублей блоков (карта блоков — байты 16..31 записи)
allb = []
for i in range(cat_slot):
    e = bytes(img[CAT+i*32:CAT+i*32+32])
    allb += [e[16+k] for k in range(16) if e[16+k] != 0]
chk("FS: нет дублей аллок-блоков", len(allb)==len(set(allb)), f"{len(allb)} блоков / {len(set(allb))} уник.")
chk("данные в границах региона (2000-C3FF)", all(DATA0+(b-1)*BLK+BLK <= CCP for b in allb))
chk("каталог: b15=число записей, карта с b16 (формат BDOS)",
    all(img[CAT+i*32+15] != 0 or img[CAT+i*32+16] != 0 for i in range(cat_slot))
    and all(img[CAT+i*32+14] == 0 for i in range(cat_slot)))
chk("каталог: >= 8 программ", len(added) >= 8, f"{len(added)} программ")
chk("пустые слоты каталога = 0xE5 (маркер конца для DIR CCP)",
    all(img[CAT + i*32] == 0xE5 for i in range(cat_slot, 64)),
    f"слоты {cat_slot}..63 = 0xE5, хвосты обнулены")

# Записываем образ ПЕРЕД headless-тестом, чтобы тест грузил новый образ.
ip = OUT/'cpm_packed.img'; ip.write_bytes(bytes(img))

# Функциональный тест (headless boot)
try:
    sys.path.insert(0, str(CI))
    from i8080_ci.headless_host import HeadlessHost
    host = HeadlessHost(project_root=str(ROOT))
    (ROOT/'roms').mkdir(exist_ok=True)
    if not (ROOT/'roms'/'micro80_font.rom').exists(): (ROOT/'roms'/'micro80_font.rom').write_bytes(bytes([0x55])*1024)
    if not (ROOT/'layouts'/'micro80.json').exists():
        (ROOT/'layouts').mkdir(exist_ok=True); (ROOT/'layouts'/'micro80.json').write_text(json.dumps({"default":"ascii"}), encoding='utf-8')
    import tomllib
    from modules.config import system_profiles
    toml_text = (ROOT/'profiles'/'micro80_cpm_full.toml').read_text(encoding='utf-8')
    toml_text = toml_text.replace("images/micro80_cpm_ram.img", "artifacts/coordinator/CPM_QUASIDISK_PACKED/cpm_packed.img")
    config = tomllib.loads(toml_text)["profiles"]["micro80_cpm_full"]
    system_profiles._external_profiles["micro80_packed"] = {
        "name": "micro80_packed", "description": "компактная упаковка 64 КиБ",
        "config": config, "filepath": ""}
    host.load_profile("micro80_packed")
    emu = host.emulator
    if hasattr(emu,"reset"): emu.reset()
    for _ in range(300000): emu.step()
    chk("headless boot: CP/M загружается", emu.pc != 0x0000, f"PC={hex(emu.pc)}")
except Exception as e:
    chk("headless boot", False, f"{type(e).__name__}: {e}")

sha = hashlib.sha256(bytes(img)).hexdigest()
passed = sum(1 for t in tests if t['pass']); total = len(tests)
report = {"image":str(ip),"sha256":sha,"size":len(img),
    "catalog":[{"name":f"{n}.{x}","size":sz,"blocks":bl} for (n,x,sz,bl) in added],
    "not_fit":[{"name":n,"reason":w} for (n,w) in not_fit],
    "tests":tests,"passed":passed,"total":total,"result":"PASS" if passed==total else "FAIL"}
(OUT/'quasidisk_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
print(f"\n=== RESULT: {passed}/{total} PASS ===")
print(f"образ: {ip.name} 65536Б sha256={sha[:16]}...")
print("QUASIDISK_RESULT", "PASS" if passed==total else "FAIL")
sys.exit(0 if passed==total else 1)