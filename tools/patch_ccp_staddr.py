# -*- coding: utf-8 -*-
"""patch_ccp_staddr.py — однобайтовый патч CCP: баг staddr в fillfcb.

Симптом (сообщение пользователя): при вводе несуществующей команды на экран
выводится мусор/рваное сообщение, затем CCP возвращается к промпту.

Причина (src/ccp/ccp.asm, строка ~492, подтверждено дизассемблером
образца _ref_micro80/github/bin/ccp.bin): в fillfcb после deblank адрес
первого непробельного символа командной строки лежит в HL, но вместо
`ld (staddr),hl` (SHLD) выполнено `ld (staddr),a` (STA) — в младший байт
двухбайтового поля staddr записывается САМ СИМВОЛ, старший байт остаётся
0xFF. comerr затем делает `ld hl,(staddr)` = 0xFFxx и печатает мусор из
области ROM монитора до первого пробела/нулевого байта.

Патч: смещение 0x245 файла ccp.bin (адрес 0xC645 при загрузке CCP@0xC400):
    было: 32 8A C4   STA C48Ah   (A → младший байт staddr)
    стало: 22 8A C4   SHLD C48Ah  (HL → staddr, обе инструкции 3 байта)

Идемпотентно: повторный запуск на уже пропатченном файле — no-op (PASS).
Применяется к _ref_micro80/github/bin/ccp.bin (вход build_quasidisk.py и
cpm_full_image_test.py); после патча образа нужно пересобрать.
"""
import sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
CCP = ROOT / "_ref_micro80" / "github" / "bin" / "ccp.bin"
OFF = 0x245                 # файл ccp.bin, адрес 0xC645 (CCP@0xC400)
OLD = bytes([0x32, 0x8A, 0xC4])   # STA C48Ah  (баг)
NEW = bytes([0x22, 0x8A, 0xC4])   # SHLD C48Ah (фикс)

data = bytearray(CCP.read_bytes())
cur = bytes(data[OFF:OFF + 3])
if cur == NEW:
    print(f"ALREADY_PATCHED {CCP.name} off=0x{OFF:X}: уже SHLD C48Ah")
elif cur == OLD:
    data[OFF:OFF + 3] = NEW
    CCP.write_bytes(bytes(data))
    print(f"PATCHED {CCP.name} off=0x{OFF:X}: {OLD.hex(' ')} -> {NEW.hex(' ')}")
else:
    print(f"UNEXPECTED off=0x{OFF:X}: {cur.hex(' ')} (ожидал {OLD.hex(' ')})")
    sys.exit(1)

# Самопроверка: C644=XCHG(EB), C645..C647=SHLD C48Ah (22 8A C4), C648=XCHG(EB)
tail = bytes(data[OFF - 1:OFF + 4])
ok = tail == bytes([0xEB, 0x22, 0x8A, 0xC4, 0xEB])
print("selfcheck:", "PASS" if ok else f"FAIL {tail.hex(' ')}")
sys.exit(0 if ok else 1)