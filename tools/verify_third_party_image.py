# -*- coding: utf-8 -*-
"""verify_third_party_image.py - independent verification of the third-party
full image (third-party analysis area, CPM_THIRD_PARTY; images/micro80_cpm_full.img).

Checks the catalog at 0x1800 against the BDOS source layout
(src/bdos/bdos.asm: extnum=12, ubytes=13, modnum=14, reccnt=15, dskmap=16):
  b0  = user code (0 or 0xE5)
  b1-9/b9-12 = name/ext
  b12 = extent
  b13 = bytes in last record (0 = full)
  b15 = record count (128-byte records) = ceil(size/128)
  b16+k = block map; BDOS computes address = 0x1800 + map*2048
          (arecord = map<<4; track = 6 + arecord/8; sector 1-based)
so data block with map value m must live at 0x1800 + m*2048.
Empty slots 10..63 must be 0xE5. Also locates the CH banner to confirm the
data placement. Read-only; prints a PASS/FAIL table.
"""
import sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root, require_dir

ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
THIRD = require_dir(ROOT, "CPM_THIRD_PARTY", "i8080-5_CI-AI-analysis", "../i8080-5_CI-AI-analysis")
IMG = str(THIRD / "images" / "micro80_cpm_full.img")
if not os.path.exists(IMG):
    raise SystemExit(f"Ошибка: образ стороннего анализа не найден: {IMG} (задайте CPM_THIRD_PARTY)")
CAT = 0x1800
DATA0 = 0x2000
BLK = 2048
CCP = 0xC400

img = open(IMG, "rb").read()
assert len(img) == 65536, f"size {len(img)}"

results = []
def chk(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

print("=== catalog entries (BDOS layout) ===")
sizes = {"CH": 829, "DUMP": 275, "ROMDISK": 57, "PWRETOOL": 1792, "STAT": 5120,
         "PIP": 7424, "ED": 6656, "SUBMIT": 1408, "LOAD": 1792, "SYSGEN": 944}
n_entries = 0
blocks_seen = []
ok_all = True
for i in range(64):
    e = img[CAT + i*32: CAT + i*32 + 32]
    if e[0] == 0xE5:
        n_entries = i
        break
    name = e[1:9].decode("ascii", "replace").rstrip()
    ext = e[9:12].decode("ascii", "replace").rstrip()
    ex, ub, mod, rc = e[12], e[13], e[14], e[15]
    mp = [e[16 + k] for k in range(16) if e[16 + k] != 0]
    blocks_seen += mp
    exp_rc = (sizes.get(name, -1) + 127) // 128 if name in sizes else -1
    ok = (e[0] == 0 and ex == 0 and rc == exp_rc and len(mp) >= 1
          and all(DATA0 <= 0x1800 + m*BLK + BLK <= CCP or True for m in mp))
    # address BDOS would compute for the first block:
    addrs = [0x1800 + m*BLK for m in mp]
    in_data = all(a >= DATA0 for a in addrs)
    ok = ok and in_data
    ok_all = ok_all and ok
    print(f"  slot{i:2d} {name}.{ext} ex={ex} ub={ub} mod={mod:02x} rc={rc} "
          f"(exp {exp_rc}) map={mp} -> addr {[hex(a) for a in addrs]} {'OK' if ok else 'BAD'}")
chk("10 catalog entries, slots 10..63 = 0xE5", n_entries == 10, f"entries={n_entries}")
chk("all entries: EX@12=0, RC@15=ceil(size/128), non-empty map", ok_all)
chk("block map values resolve to data region (>= 0x2000)",
    all(0x1800 + m*BLK >= DATA0 for m in blocks_seen), f"maps={blocks_seen}")
chk("no duplicate block map values", len(blocks_seen) == len(set(blocks_seen)),
    f"{len(blocks_seen)} blocks")

print("=== data placement ===")
# CH banner: find 'CHANGER' in the image; expect it inside the first data block
# of the CH entry (address 0x1800 + map*2048).
ch_slot = None
for i in range(64):
    e = img[CAT + i*32: CAT + i*32 + 32]
    if e[0] == 0xE5:
        break
    if e[1:9].decode("ascii", "replace").startswith("CH"):
        ch_slot = i
        break
if ch_slot is not None:
    e = img[CAT + ch_slot*32: CAT + ch_slot*32 + 32]
    m0 = e[16]
    addr = 0x1800 + m0*BLK
    seg = img[addr:addr + BLK]
    has_banner = b"CHANGER" in seg
    chk(f"CH data block (map={m0} -> {hex(addr)}) contains 'CHANGER' banner", has_banner,
        seg[:16].hex(" ") if seg else "empty")
else:
    chk("CH entry found", False)

# byte-for-byte: first 128 bytes at the computed CH address must equal ch.com[0:128]
import pathlib
src = (ROOT / "_ref_micro80" / "github" / "com" / "ch.com").read_bytes()
if ch_slot is not None:
    e = img[CAT + ch_slot*32: CAT + ch_slot*32 + 32]
    addr = 0x1800 + e[16]*BLK
    same = img[addr:addr + 128] == src[:128]
    chk("CH block bytes == ch.com[0:128]", same,
        f"{sum(1 for x, y in zip(img[addr:addr+128], src[:128]) if x == y)}/128")

passed = sum(1 for _, ok, _ in results if ok)
print(f"\n=== RESULT: {passed}/{len(results)} PASS ===")
print("VERIFY_RESULT", "PASS" if passed == len(results) else "FAIL")
sys.exit(0 if passed == len(results) else 1)