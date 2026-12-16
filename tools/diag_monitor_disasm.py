# -*- coding: utf-8 -*-
"""Дизассеяблер routines монитора: InputSymbol F803, скан клавиатуры."""
import sys, os
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root(); CI = ROOT / "8080-5-CI-App"  # --root PATH > CPM_ROOT > каталог запуска
sys.path.insert(0, str(CI)); os.chdir(str(CI))

rom = (ROOT / "roms" / "micro80_monitor.bin").read_bytes()
mem = {0xF800 + i: b for i, b in enumerate(rom)}

from i8080_ci.disassembler import I8080Disassembler
dis = I8080Disassembler()
# Дизассеяблер F800-F880 (entry points + keyboard scan)
text = dis.disassemble(mem, 0xF800, 0x80)
print("=== Monitor F800-F880 ===")
print(text if isinstance(text, str) else "\n".join(str(x) for x in text))