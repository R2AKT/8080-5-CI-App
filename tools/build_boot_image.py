# -*- coding: utf-8 -*-
"""build_boot_image.py — пересборка минимального boot-only образа Micro-80 CP/M.

images/micro80_cpm_boot.img — «boot»-вариант образа: достаточно, чтобы загрузиться
в CCP (A>) со sign-on BIOS, без каталога программ. Пересобирается из актуальных
модулей _ref_micro80/github/bin (конвертированные исходники Intel 8080).

Layout (64 КиБ):
  0x0000  вектор  JP DA00 (BIOS BOOT)
  0xC400  CCP     (bin/ccp.bin)
  0xCC00  BDOS    (bin/bdos.bin)
  0xDA00  BIOS    (bin/bios.bin — sign-on «*MikrO/80* CP/M 2.2» + HELLO верхним регистром)
  0xF500  TERM    (bin/term.bin)
  0x1800  каталог: все 64 слота = 0xE5 (пусто; boot-only, программ нет)

Тест: структура (размер/вектор/размещение системы/пустой каталог/HELLO) + headless boot.
Отчёт: artifacts/coordinator/CPM_BOOT_IMAGE/boot_image_report.json.
Headless-тест: профиль micro80_cpm_full с заменой образа квазидиска на boot-only.

Запуск:  python tools\\build_boot_image.py [--root PATH]  (рабочий каталог: --root > CPM_ROOT > каталог запуска)
Код возврата: 0 = PASS, 1 = FAIL.
"""
import json, sys, hashlib
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root(); REF = ROOT/'_ref_micro80'/'github'; CI = ROOT
OUT = ROOT/'artifacts'/'coordinator'/'CPM_BOOT_IMAGE'; OUT.mkdir(parents=True, exist_ok=True)
CAT = 0x1800; CCP = 0xC400
# Система: (имя модуля в bin/, адрес размещения) — тот же набор, что в build_quasidisk.
SYS = [("ccp", 0xC400), ("bdos", 0xCC00), ("bios", 0xDA00), ("term", 0xF500)]

img = bytearray(65536)
def put(a, d): img[a:a+len(d)] = d

# Вектор + система
put(0x0000, bytes([0xC3, 0x00, 0xDA]))                       # JP DA00
loaded = []
for name, addr in SYS:
    p = REF/'bin'/f"{name}.bin"
    if p.exists():
        put(addr, p.read_bytes()); loaded.append((name, addr, p.stat().st_size))
    else:
        print(f"  [WARN] отсутствует bin/{name}.bin — пропущен")

# Пустой каталог: все 64 слота = 0xE5 (маркер конца для DIR CCP), хвосты обнулены.
for i in range(64):
    img[CAT + i*32] = 0xE5

# === ТЕСТ ===
tests = []
def chk(name, ok, detail=""):
    tests.append({"check": name, "pass": bool(ok), "detail": detail})
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

chk("образ ровно 64КБ", len(img) == 65536, f"{len(img)} Б")
chk("вектор JP DA00", img[0] == 0xC3 and img[1] == 0x00 and img[2] == 0xDA)
chk("система размещена (CCP/BDOS/BIOS/TERM)",
    all(any(img[a:a+256]) for a in (0xC400, 0xCC00, 0xDA00, 0xF500)),
    ", ".join(f"{n}@{a:04X}({s}Б)" for n, a, s in loaded))
chk("каталог пуст (boot-only): все 64 слота = 0xE5",
    all(img[CAT + i*32] == 0xE5 for i in range(64)))
chk("BIOS содержит HELLO верхним регистром",
    b"RECOMPILED IN 8080-5 CI PROJECT (C) R2AKT" in bytes(img))

# Записываем образ ПЕРЕД headless-тестом, чтобы тест грузил новый образ (не прежний прототип).
ip = ROOT/'images'/'micro80_cpm_boot.img'; ip.write_bytes(bytes(img))

# Функциональный тест (headless boot) — тот же паттерн, что в build_quasidisk.
try:
    sys.path.insert(0, str(CI))
    from i8080_ci.headless_host import HeadlessHost
    host = HeadlessHost(project_root=str(ROOT))
    (ROOT/'roms').mkdir(exist_ok=True)
    if not (ROOT/'roms'/'micro80_font.rom').exists():
        (ROOT/'roms'/'micro80_font.rom').write_bytes(bytes([0x55])*1024)
    if not (ROOT/'layouts'/'micro80.json').exists():
        (ROOT/'layouts').mkdir(exist_ok=True)
        (ROOT/'layouts'/'micro80.json').write_text(json.dumps({"default": "ascii"}), encoding='utf-8')
    import tomllib
    from modules.config import system_profiles
    toml_text = (ROOT/'profiles'/'micro80_cpm_full.toml').read_text(encoding='utf-8')
    toml_text = toml_text.replace("images/micro80_cpm_full.img", "images/micro80_cpm_boot.img")
    config = tomllib.loads(toml_text)["profiles"]["micro80_cpm_full"]
    system_profiles._external_profiles["micro80_boot"] = {
        "name": "micro80_boot", "description": "boot-only вариант образа",
        "config": config, "filepath": ""}
    host.load_profile("micro80_boot")
    emu = host.emulator
    if hasattr(emu, "reset"): emu.reset()
    for _ in range(300000): emu.step()
    chk("headless boot: CP/M загружается", emu.pc != 0x0000, f"PC={hex(emu.pc)}")
except Exception as e:
    chk("headless boot", False, f"{type(e).__name__}: {e}")

sha = hashlib.sha256(bytes(img)).hexdigest()
passed = sum(1 for t in tests if t['pass']); total = len(tests)
report = {"image": str(ip), "sha256": sha, "size": len(img),
          "system": [{"name": n, "addr": f"0x{a:04X}", "size": s} for n, a, s in loaded],
          "catalog": "empty (boot-only)", "tests": tests,
          "passed": passed, "total": total, "result": "PASS" if passed == total else "FAIL"}
(OUT/'boot_image_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
print(f"\n=== RESULT: {passed}/{total} PASS ===")
print(f"образ: {ip.name} 65536Б sha256={sha[:16]}...")
print("BOOT_IMAGE_RESULT", "PASS" if passed == total else "FAIL")
sys.exit(0 if passed == total else 1)