# -*- coding: utf-8 -*-
"""verify_third_party_unknown_cmd_fix.py — независимая перепроверка фикса
«мусор при неизвестной команде» (сторонний анализ, коммит 5dd2361 в
область стороннего анализа (CPM_THIRD_PARTY) БЕЗ эмулятора: байты и SHA.

Проверяет:
  1. их образы images/micro80_cpm.img (base) и images/micro80_cpm_full.img:
     SHA-256 == заявленные в коммите 5dd2361; байт патча C645 == 22 8A C4
     (SHLD C48Ah вместо STA C48Ah); паттерн 32 8A C4 в образе отсутствует;
  2. наш образ CPM_QUASIDISK_PACKED/cpm_packed.img (фикс на уровне входа
     сборки _ref_micro80/github/bin/ccp.bin): те же байтовые проверки;
  3. контекст патча в обоих образах: comaddr@C488 = 08 C4 (combuf C408).

Запуск: python tools/verify_third_party_unknown_cmd_fix.py
"""
import hashlib
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root, require_dir
ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
THIRD = require_dir(ROOT, "CPM_THIRD_PARTY", "i8080-5_CI-AI-analysis", "../i8080-5_CI-AI-analysis")

EXPECTED_SHA = {
    "micro80_cpm.img": "e967f4b98ce92761a2d37b52997679685662ce06714b845cf2cf4febe3d40c34",
    "micro80_cpm_full.img": "4441c628a5a4c351d0e6ac49aa63700f5f7350dc2348a7368acd8822f0860e09",
}
PATCHED = bytes([0x22, 0x8A, 0xC4])    # SHLD C48Ah (фикс)
BUGGY = bytes([0x32, 0x8A, 0xC4])      # STA C48Ah  (баг)
COMADDR = bytes([0x08, 0xC4])          # comaddr = C408 (combuf)

passed = total = 0
def chk(name, ok, detail=""):
    global passed, total
    total += 1
    passed += bool(ok)
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

targets = [
    ("сторонний base  micro80_cpm.img", THIRD / "images" / "micro80_cpm.img", True),
    ("сторонний full  micro80_cpm_full.img", THIRD / "images" / "micro80_cpm_full.img", True),
    ("наш  cpm_packed.img", ROOT / "artifacts" / "coordinator" / "CPM_QUASIDISK_PACKED" / "cpm_packed.img", False),
]
for label, path, check_sha in targets:
    print(f"--- {label}")
    img = path.read_bytes()
    chk("образ ровно 64КБ", len(img) == 65536, f"{len(img)} Б")
    chk("патч на месте: C645 = 22 8A C4 (SHLD C48Ah)", img[0xC645:0xC648] == PATCHED)
    chk("остатков бага нет: паттерн 32 8A C4 встречается 0 раз",
        bytes(BUGGY) not in img)
    chk("comaddr@C488 = 08 C4 (combuf C408)", img[0xC488:0xC48A] == COMADDR)
    if check_sha:
        sha = hashlib.sha256(img).hexdigest()
        name = path.name
        chk("SHA-256 == заявленному в коммите 5dd2361", sha == EXPECTED_SHA[name], sha[:16] + "…")

print(f"\n=== RESULT: {passed}/{total} PASS ===")
print("VERIFY_RESULT", "PASS" if passed == total else "FAIL")
sys.exit(0 if passed == total else 1)