# -*- coding: utf-8 -*-
"""Дизассеяблер InputSymbol (FF41) + GetKeyboardStatus (FFEE) + скан клавиатуры."""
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

def show(start, length, title):
    print(f"=== {title} (0x{start:04X}, {length} B) ===")
    text = dis.disassemble(mem, start, length)
    lines = text if isinstance(text, str) else text
    if isinstance(lines, str):
        print(lines)
    else:
        for t in lines:
            if isinstance(t, tuple) and len(t) >= 3:
                print(f"  {t[0]:04X}: {t[2]}")
            else:
                print(f"  {t}")

show(0xFF41, 0x60, "InputSymbol FF41")
show(0xFFEE, 0x30, "GetKeyboardStatus FFEE")