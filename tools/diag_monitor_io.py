# -*- coding: utf-8 -*-
"""Диагностика консольного ввода: где монитор читает клавиатуру, трассировка PC."""
import sys, os
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root(); CI = ROOT / "8080-5-CI-App"  # --root PATH > CPM_ROOT > каталог запуска
sys.path.insert(0, str(CI)); os.chdir(str(ROOT))

rom = (ROOT / "roms" / "micro80_monitor.bin").read_bytes()
print(f"monitor ROM: {len(rom)} B")
# IN port (DB xx) и OUT port (D3 xx) в мониторе
print("=== IN/OUT порты в мониторе (адрес: опкоды) ===")
for i in range(len(rom) - 1):
    b = rom[i]
    if b == 0xDB and i + 1 < len(rom):  # IN port
        port = rom[i + 1]
        if 0x00 <= port <= 0x40:
            print(f"  F800+{i:04x} = {0xF800+i:04x}: IN {port:02X}h")
    if b == 0xD3 and i + 1 < len(rom):  # OUT port
        port = rom[i + 1]
        if 0x00 <= port <= 0x40:
            print(f"  F800+{i:04x} = {0xF800+i:04x}: OUT {port:02X}h")