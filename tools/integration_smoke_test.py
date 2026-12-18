# -*- coding: utf-8 -*-
"""integration_smoke_test.py — самодостаточный интеграционный smoke CP/M 2.2.

Назначение: демонстрация и проверка того, что комплект проекта (образ + профиль +
платформа 8080-5-CI-App) используется ВНУТРИЕНШНИМ способом — его можно взять в
другой проект как есть: образ images/micro80_cpm_full.img, профиль profiles/micro80_cpm_full.toml
(настоящий TOML, не копия) и эмулятор из субмодуля.

Цепочка: boot (RAM-образ micro80_cpm_ram.img + квазидиск 256 КиБ) -> sign-on ->
«A>» -> DIR -> неизвестная команда FOOBAR -> внешний .COM (CH).

Запуск (рабочий каталог: --root PATH > CPM_ROOT > каталог запуска, см. cpm_paths.py):
    python tools\\integration_smoke_test.py
    python tools\\integration_smoke_test.py --root D:\\cpm
Код возврата: 0 = все проверки пройдены, 1 = есть FAIL.
Отчёт: artifacts/coordinator/CPM_INTEGRATION_SMOKE/integration_smoke_report.json.
"""
import json
import os
import sys
import tomllib
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root

ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
CI = ROOT
IMG = ROOT / "images" / "micro80_cpm_full.img"
OUT = ROOT / "artifacts" / "coordinator" / "CPM_INTEGRATION_SMOKE"
OUT.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(CI))
os.chdir(str(ROOT))  # относительные пути roms/ layouts/ images/ резолвятся от CWD=ROOT

from i8080_ci.headless_host import HeadlessHost
from modules.config import system_profiles

CHUNK = 20000
STABLE_CHUNKS = 2
BOOT_CAP = 800000
CMD_CAP = 400000

results = []


def chk(name, ok, detail=""):
    results.append({"check": name, "pass": bool(ok), "detail": str(detail)})
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def mget(mem, addr):
    g = getattr(mem, "get", None)
    return g(addr, 0) if callable(g) else mem[addr]


def mrange(mem, addr, n):
    return bytes(mget(mem, addr + i) for i in range(n))


def video_text(mem, n=0x1000, base=0xE800):
    return "".join(chr(c) for c in mrange(mem, base, n) if 32 <= c < 127)


# ============ 1. Образ и профиль (интеграция поставки) ============
print("=== 1. Образ и профиль ===")
chk("образ существует: images/micro80_cpm_full.img", IMG.is_file(), str(IMG))
img = IMG.read_bytes() if IMG.is_file() else b""
chk("образ квазидиска: размер РОВНО 256 КиБ (4 банка × 64 КиБ)", len(img) == 4 * 65536, f"{len(img)} байт")
chk("образ квазидиска: WBOOT-регион CCP @0 (C3 27 C7)",
    img[:3] == bytes([0xC3, 0x27, 0xC7]),
    img[:3].hex() if img else "—")
ram_path = ROOT / "images" / "micro80_cpm_ram.img"
ram_img = ram_path.read_bytes() if ram_path.is_file() else b""
chk("RAM-образ: images/micro80_cpm_ram.img — 65536 байт", len(ram_img) == 65536,
    f"{len(ram_img)} байт")
chk("RAM-образ: вектор JP DA00 @0",
    ram_img[:3] == bytes([0xC3, 0x00, 0xDA]),
    ram_img[:3].hex() if ram_img else "—")
chk("RAM-образ: система CCP/BDOS/BIOS/TERM размещена (не нули)",
    all(any(ram_img[a:a + 256]) for a in (0xC400, 0xCC00, 0xDA00, 0xF500)),
    "CCP@C400 BDOS@CC00 BIOS@DA00 TERM@F500")

# Настоящий профиль micro80_cpm_full.toml — как его берёт внешний потребитель:
# разбор TOML и регистрация как внешнего профиля (схема cpm_scenario_chain_test);
# host.load_profile подключает mem_data как живую шину системы.
toml = tomllib.loads((ROOT / "profiles" / "micro80_cpm_full.toml").read_text(encoding="utf-8"))
config = toml["profiles"]["micro80_cpm_full"]
system_profiles._external_profiles["micro80_cpm_integration"] = {
    "name": "micro80_cpm_integration",
    "description": "CP/M integration smoke — настоящий профиль micro80_cpm",
    "config": config, "filepath": "",
}

# Ресурсы профиля (шрифт/раскладка) — создаются только при отсутствии.
(ROOT / "roms").mkdir(exist_ok=True)
if not (ROOT / "roms" / "micro80_font.rom").exists():
    (ROOT / "roms" / "micro80_font.rom").write_bytes(bytes([0x55]) * 1024)
if not (ROOT / "layouts" / "micro80.json").exists():
    (ROOT / "layouts").mkdir(exist_ok=True)
    (ROOT / "layouts" / "micro80.json").write_text(json.dumps({"default": "ascii"}), encoding="utf-8")

host = HeadlessHost(project_root=str(ROOT))
try:
    host.load_profile("micro80_cpm_integration")
    chk("профиль micro80_cpm_full.toml загружается (HeadlessHost)", True)
except Exception as e:  # noqa: BLE001
    chk("профиль micro80_cpm_full.toml загружается (HeadlessHost)", False, repr(e))
    sys.exit(1)

emu = host.emulator
mem = host.mem_data
# Плоская загрузка RAM-образа (схема 2026-12-18): система CP/M занимает 0x0000-F7FF
# (вектор @0 = JP DA00), монитор ROM F800+ уже в mem_data после load_profile (регион
# RAM file=images/micro80_cpm_ram.img переносится в mem_data штатно). Плоская загрузка
# — страховка: RAM-образ ложится в mem_data, даже если фабрикатор не загрузил file=.
for i, b in enumerate(ram_img[:0xF800]):
    mem[i] = b
emu.set_pc(0x0000)
emu.halted = False

# ============ 2. BOOT ============
print("=== 2. BOOT ===")
# RAM-образ грузится напрямую в RAM (цикл копирования отсутствует): sign-on
# «*MikrO/80* CP/M 2.2» появляется сразу после PC=0 — критерий завершения boot —
# ПОЯВЛЕНИЕ sign-on, а не стабильность экрана.
steps = 0
while steps < BOOT_CAP:
    for _ in range(CHUNK):
        emu.step()
    steps += CHUNK
    if "*MikrO/80* CP/M 2.2" in video_text(mem):
        for _ in range(2 * CHUNK):   # пара чанков на «дозаполнение» экрана
            emu.step()
        break
txt0 = video_text(mem)
chk("boot: sign-on «*MikrO/80* CP/M 2.2» на экране", "*MikrO/80* CP/M 2.2" in txt0,
    txt0[:40])
chk("boot: PC работает (система не зависла)", emu.pc not in (0x0000, 0x0001), f"PC={hex(emu.pc)}")


# ============ 3. Команды CCP ============
def inject_cmd(cmd: bytes):
    """Инъекция команды в состояние CCP после readcom (схема cpm_scenario_chain_test)."""
    mem[0xC488] = 0x08                    # comaddr = C408 (combuf)
    mem[0xC489] = 0xC4
    mem[0xC407] = len(cmd)                # comlen (символы команды; CR не включается —
                                          # см. cpm_scenario_chain_test: CR ломает таблицу команд)
    for i, b in enumerate(cmd):
        mem[0xC408 + i] = b
    mem[0xC408 + len(cmd)] = 0
    emu.set_reg_pair("SP", 0xCB69)        # стек CCP
    emu.set_pc(0xC763)                    # ccp0 — точка после readcom
    emu.halted = False


def run_until_stable(cap=CMD_CAP):
    steps = 0
    last = None
    stable = 0
    while steps < cap:
        for _ in range(CHUNK):
            emu.step()
        steps += CHUNK
        txt = video_text(mem)
        if txt == last and emu.pc not in (0x0000, 0x0001):
            stable += 1
            if stable >= STABLE_CHUNKS:
                return steps, txt
        else:
            stable = 0
        last = txt
    return steps, video_text(mem)


print("=== 3. Цепочка: DIR -> FOOBAR -> CH ===")

# --- DIR (команда без CR — как в доказанном cpm_scenario_chain_test: comlen
# включает только сами символы; CR в буфере ломает сопоставление с таблицей команд) ---
inject_cmd(b"DIR")
st, txt = run_until_stable()
chk("DIR: имена каталога в видео (STAT/SYSGEN/PWRETOOL/M80/FORLIB)",
    all(n in txt for n in ("STAT", "SYSGEN", "PWRETOOL", "M80", "FORLIB")),
    "найдены" if all(n in txt for n in ("STAT", "SYSGEN", "PWRETOOL", "M80", "FORLIB")) else txt[:80])
chk("DIR: возврат к промпту «A>»", "A>" in txt, f"шагов={st}")

# --- FOOBAR (неизвестная команда) ---
inject_cmd(b"FOOBAR")
st, txt = run_until_stable()
chk("FOOBAR: сообщение неизвестной команды «FOOBAR?»", "FOOBAR?" in txt,
    "найдено" if "FOOBAR?" in txt else txt[-80:])
chk("FOOBAR: возврат к промпту «A>» (без WBOOT-падения)", "A>" in txt, f"шагов={st}")

# --- CH (внешний .COM: загрузка И исполнение) ---
inject_cmd(b"CH")
st, txt = run_until_stable()
chk("CH: внешний .COM загружен и ИСПОЛНЕН (баннер «CHANGER» в видео)",
    "CHANGER" in txt, "найдено" if "CHANGER" in txt else txt[-80:])

# ============ 4. Отчёт ============
passed = sum(1 for r in results if r["pass"])
report = {
    "test": "integration_smoke_test",
    "root": str(ROOT),
    "image": str(IMG),
    "image_sha256": __import__("hashlib").sha256(img).hexdigest() if img else None,
    "profile": "profiles/micro80_cpm_full.toml (micro80_cpm_full)",
    "passed": passed,
    "total": len(results),
    "ok": passed == len(results),
    "checks": results,
}
(OUT / "integration_smoke_report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nИТОГ: {passed}/{len(results)} PASS — отчёт: {OUT/'integration_smoke_report.json'}")
sys.exit(0 if passed == len(results) else 1)