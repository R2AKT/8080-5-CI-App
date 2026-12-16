# -*- coding: utf-8 -*-
"""diag_ccp_disasm.py - disassemble the CCP from a CP/M image to inspect the
command-parsing / unknown-command path (fillfcb, comerr, userfunc) in the
SHIPPED binary (not just the source).

Usage: python tools/diag_ccp_disasm.py [image_path] [ccp_addr] [length]
Defaults: cpm_packed.img, CCP=0xC400, length=0x800 (up to BDOS@CC00).
Writes the full disassembly to artifacts/coordinator/CPM_LAUNCH_TEST/ccp_disasm.txt
and prints the regions of interest (fillfcb staddr store, comerr, userfunc).
"""
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
sys.path.insert(0, str(ROOT / "8080-5-CI-App"))
from i8080_ci.disassembler import I8080Disassembler

img_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "artifacts/coordinator/CPM_QUASIDISK_PACKED/cpm_packed.img"
ccp = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0xC400
length = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x800

img = img_path.read_bytes()
mem = {i: b for i, b in enumerate(img[:0x10000])}
dis = I8080Disassembler()
lines = dis.disassemble(mem, ccp, length)

out = ROOT / "artifacts/coordinator/CPM_LAUNCH_TEST/ccp_disasm.txt"
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, "w", encoding="utf-8") as f:
    for addr, size, asm, undoc, target in lines:
        f.write(f"{addr:04X}: {asm}\n")
print(f"disassembled {len(lines)} lines -> {out}")

# Print a compact view: addr: asm, to inspect the command path.
for addr, size, asm, undoc, target in lines:
    print(f"{addr:04X}: {asm}")