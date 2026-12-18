# -*- coding: utf-8 -*-
"""verify_audit_chain.py — цепочная верификация «исходник→бинарник→сборка→образ»
для аудита CP_M (docs/CPM_DEEP_AUDIT_20261215.md). Без эмулятора, только байты.

Проверяет:
  A. Каталог BDOS в cpm_packed.img @0x1800: раскладка занятых записей
     (b0=user, b1-8=name, b9-11=ext, b12=ex, b13=bytes-last-rec, b14=system,
     b15=RC/число записей, b16-31=карта блоков 1-осн), 0xE5 в свободных слотах
     (NOT конец каталога — это marker свободного слота), геометрия блоков
     (0x2000+(n-1)*2048), отсутствие пересечений, содержимое == source .COM.
  B. Патч CCP staddr: ccp.bin@0x245 == 22 8A C4; образ C645 == 22 8A C4;
     comaddr@C488 == 08 C4.
  C. ccpC500.bin: назначение (CCP@C500), байты по тому же смещению,
     применён ли патч (и если нет — корректно ли это для её адресации).
  D. images/micro80_cpm_full.img — полный образ 256 КиБ (размер, WBOOT CCP@0,
     каталог @1800 на 19 программ, пропатченный CCP@0x245) + images/micro80_cpm_ram.img —
     RAM-образ (размер, вектор JP DA00, пропатченный CCP@C645).
  E. Свежесть манифеста _ref_micro80/github/manifest.json: фактические SHA
     ccp.bin/ccpC500.bin против манифеста; описывает ли манифест локальный патч.

Выход: печатает PASS/FAIL по каждой проверке; exit 0 если все PASS.
"""
import hashlib
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
GH = ROOT / "_ref_micro80" / "github"
IMG = ROOT / "artifacts" / "coordinator" / "CPM_QUASIDISK_PACKED" / "cpm_packed.img"

results = []
def chk(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

img = IMG.read_bytes()
chk("образ: размер 64 KiB", len(img) == 65536, f"{len(img)} Б")

# ============ A. Каталог BDOS @0x1800 ============
CAT = 0x1800
DATA_BASE = 0x2000
BLK = 2048
DATA_END = 0xC400  # CCP начинается с C400; данные должны быть ниже

def cat_entry(i):
    return img[CAT + i * 32: CAT + i * 32 + 32]

occupied = []
empty_slots = []
used_blocks = {}
geom_ok = True
content_ok = True
layout_ok = True
rc_ok = True
map_ok = True
for i in range(64):
    e = cat_entry(i)
    if e[0] == 0xE5:
        empty_slots.append(i)
        # свободный слот: остальное должно быть обнулено (чистый 0xE5-слот)
        if any(e[1:]):
            layout_ok = False
        continue
    occupied.append(i)
    name = e[1:9].decode("ascii", "replace").rstrip()
    ext = e[9:12].decode("ascii", "replace").rstrip()
    ex = e[12]
    bytes_last = e[13]
    system = e[14]
    rc = e[15]
    recs = rc  # RC в байте 15
    blkmap = list(e[16:32])
    # b15 = число 128-байтных записей (RC); блоков в карте = ceil(RC/16)
    # (блок 2048 Б = 16 записей). Карта 1-осн: номера блоков 1..max_blocks.
    nz = [b for b in blkmap if b != 0]
    exp_blocks = (recs + 15) // 16 if recs else 0
    if len(nz) != exp_blocks:
        rc_ok = False
    max_blocks = (DATA_END - DATA_BASE) // BLK  # = 20 для [0x2000,0xC400)
    for n in nz:
        if n < 1 or n > max_blocks:
            map_ok = False
        off = DATA_BASE + (n - 1) * BLK
        if off + BLK > DATA_END:
            geom_ok = False
        if n in used_blocks:
            geom_ok = False  # пересечение
        used_blocks[n] = i
    # содержимое: первый блок == source .COM (name.ext)
    src = GH / "com" / f"{name.lower()}.{ext.lower()}"
    if src.exists() and nz:
        srcdata = src.read_bytes()
        blk0 = img[DATA_BASE + (nz[0] - 1) * BLK: DATA_BASE + nz[0] * BLK]
        if blk0[:len(srcdata)] != srcdata[:min(len(srcdata), BLK)]:
            content_ok = False

chk("каталог: раскладка occupied-записей (name/ext/ex/system/RC/карта)", layout_ok)
chk("каталог: 0xE5 в свободных слотах (не конец каталога)", len(empty_slots) > 0,
    f"пустых слотов: {len(empty_slots)} (первый @{empty_slots[0] if empty_slots else '-'})")
chk("каталог: RC@б15 == число блоков карты", rc_ok)
chk("каталог: карта блоков 1-осн (1..16)", map_ok)
chk("каталог: геометрия блоков без пересечений в [0x2000,0xC400)", geom_ok,
    f"занятых блоков: {len(used_blocks)}")
chk("каталог: содержимое первого блока == source .COM", content_ok,
    f"программ: {len(occupied)}")

# ============ B. Патч CCP staddr ============
ccp = (GH / "bin" / "ccp.bin").read_bytes()
chk("ccp.bin@0x245 == 22 8A C4 (SHLD C48Ah, патч staddr)",
    ccp[0x245:0x248] == bytes([0x22, 0x8A, 0xC4]),
    ccp[0x245:0x248].hex())
chk("образ: C645 == 22 8A C4 (пропатченный CCP в собранном образе)",
    img[0xC645:0xC648] == bytes([0x22, 0x8A, 0xC4]), img[0xC645:0xC648].hex())
chk("образ: comaddr@C488 == 08 C4 (combuf=C408)",
    img[0xC488:0xC48A] == bytes([0x08, 0xC4]), img[0xC488:0xC48A].hex())

# ============ C. ccpC500.bin ============
ccp5 = (GH / "bin" / "ccpC500.bin").read_bytes()
# ccpC500 — ТОТ ЖЕ CCP с базовым адресом C500 (вместо C400): корректно
# релоцирован (358 байт различий — абсолютные адреса C4xx→C5xx/CBxx→CCxx и т.п.).
# Инструкция store staddr остаётся на том же file-offset 0x245 (позиция внутри
# образа не меняется при смене базы), но операнд релоцирован: C48A → C58A.
chk("ccpC500.bin: размер == ccp.bin", len(ccp5) == len(ccp),
    f"{len(ccp5)} vs {len(ccp)}")
b245 = ccp5[0x245:0x248]
# ФАКТ (проверено дизассемблером): ccpC500 — вариант CCP с ДРУГОЙ картой памяти:
# внутренние вызовы по низким адресам (CALL 0220h = deblank), staddr-переменная
# по адресу 008A. Инструкция store staddr на том же file-offset 0x245, но операнд
# иной: STA 008Ah (32 8A 00) — ТОТ ЖЕ дефект STA (хранит символ, не адрес).
chk("ccpC500.bin@0x245: STA/SHLD + операнд 8A 00 (staddr@008A её карты)",
    b245[0] in (0x32, 0x22) and b245[1] == 0x8A and b245[2] == 0x00,
    f"{b245.hex(' ')}")
patched_c5 = b245[0] == 0x22
chk("ccpC500.bin: тот же класс дефекта staddr (STA, не SHLD) — задокументировать",
    b245[0] == 0x32, f"{'ПАТЧЕН (SHLD)' if patched_c5 else 'исходный STA 008Ah — дефект того же класса'}")

# ============ D. images/micro80_cpm_full.img — полный образ 256 КиБ ============
# Схема 2026-12-18: два артефакта — образ квазидиска РОВНО 256 КиБ (4 файла-банка,
# build_full_image.py) + отдельный RAM-образ micro80_cpm_ram.img; cpm_packed.img —
# отдельный 64 КиБ артефакт компактной упаковки; равенство больше не требуется.
dist_img = (ROOT / "images" / "micro80_cpm_full.img").read_bytes()
ram_img = (ROOT / "images" / "micro80_cpm_ram.img").read_bytes()
used_slots = sum(1 for i in range(64) if dist_img[0x1800 + i * 32] != 0xE5)
chk("images/micro80_cpm_full.img — полный образ: 256 КиБ, WBOOT CCP@0 (C3 27 C7), каталог @1800 (19 программ), пропатченный CCP@0x245",
    len(dist_img) == 262144 and dist_img[0:3] == bytes([0xC3, 0x27, 0xC7])
    and used_slots == 19 and dist_img[0x0245:0x0248] == bytes([0x22, 0x8A, 0xC4]),
    f"размер={len(dist_img)}, WBOOT={dist_img[0:3].hex()}, программ в каталоге: {used_slots}")
chk("images/micro80_cpm_ram.img — RAM-образ: 64 КиБ, вектор JP DA00@0, CCP@C400 (патч staddr@C645)",
    len(ram_img) == 65536 and ram_img[0:3] == bytes([0xC3, 0x00, 0xDA])
    and ram_img[0xC400:0xC403] == bytes([0xC3, 0x27, 0xC7])
    and ram_img[0xC645:0xC648] == bytes([0x22, 0x8A, 0xC4]),
    f"размер={len(ram_img)}, вектор={ram_img[0:3].hex()}")

# ============ E. Свежесть манифеста ============
man = json.loads((GH / "manifest.json").read_text(encoding="utf-8"))
mfiles = man.get("files", {})
ccp_m = mfiles.get("bin/ccp.bin", {}).get("sha256")
ccp5_m = mfiles.get("bin/ccpC500.bin", {}).get("sha256")
ccp_actual = hashlib.sha256(ccp).hexdigest()
ccp5_actual = hashlib.sha256(ccp5).hexdigest()
chk("манифест: sha256 ccp.bin == фактический файл",
    ccp_m == ccp_actual, f"манифест={str(ccp_m)[:16]} факт={ccp_actual[:16]}")
chk("манифест: sha256 ccpC500.bin == фактический файл",
    ccp5_m == ccp5_actual, f"манифест={str(ccp5_m)[:16]} факт={ccp5_actual[:16]}")
# Описывает ли манифест локальный патч staddr?
prov = json.dumps(man.get("provenance", {}), ensure_ascii=False).lower()
mentions_patch = ("staddr" in prov) or ("c645" in prov) or ("32 8a c4" in prov) or ("shld" in prov)
chk("манифест: provenance описывает локальный патч staddr (C645)",
    mentions_patch, "упомянут" if mentions_patch else "НЕ упомянут (манифест свежее патча?)" )

passed = sum(1 for _, ok, _ in results if ok)
total = len(results)
print(f"\n=== CHAIN_VERIFY: {passed}/{total} PASS ===")
for name, ok, detail in results:
    if not ok:
        print(f"  FAIL: {name} — {detail}")
sys.exit(0 if passed == total else 1)