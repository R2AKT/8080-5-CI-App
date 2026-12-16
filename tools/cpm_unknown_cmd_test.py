# -*- coding: utf-8 -*-
"""cpm_unknown_cmd_test.py — динамическая проверка поведения CCP при вводе
НЕСУЩЕСТВУЮЩЕЙ команды (симптом: «мусор и рваное сообщение, затем перезапуск CCP»).

Баг (подтверждён дизассемблером ccp.bin, addr 0xC645 = file off 0x245):
в fillfcb после deblank адрес первого непробельного символа (HL) не сохранялся
в staddr — вместо `SHLD staddr` (22 8A C4) выполнено `STA staddr` (32 8A C4),
т.е. в младший байт поля staddr (ds 2) писался сам символ, старший байт
оставался 0xFF. comerr затем делал `LHLD staddr` = 0xFFxx и печатал мусор из
области ROM монитора до первого пробела/нулевого байта.

Фикс: однобайтовый патч _ref_micro80/github/bin/ccp.bin 0x245: 32 -> 22
(SHLD C48Ah); образы пересобраны build_quasidisk.py / cpm_full_image_test.py.

Тест (headless, без клавиатуры — детерминированная инъекция команды):
  1. boot образа (та же схема, что cpm_launch_test: RAM 0-F7FF + монитор F800+);
  2. sign-on в видеопамяти;
  3. инъекция командного буфера CCP: comlen@C407=7, combuf@C408="FOOBAR\\r"+0
     (состояние после readcom), PC=0xC763 (ccp0 — точка после readcom),
     SP=0xCB69 (стек CCP, как LXI SP,CB69h в главном цикле);
  4. выполнение до возврата к промпту (comerr -> JP C74D -> prompt -> readcom);
  5. проверки:
     a) staddr@C48A:C48B == 08 C4 (адрес первого непробельного символа combuf);
     b) на экране появляется «FOOBAR?» (команда + '?' от comerr);
     c) CCP не упал: PC != 0 (нет WBOOT-цикла от падения в 0000h), система жива;
     d) повторный промпт «A>» после сообщения (CCP вернулся в главный цикл).

Запуск:  python tools/cpm_unknown_cmd_test.py [образ] [имя_отчёта]
Пример «до/после»: скопировать образ, вернуть баг-байт 0xC645=0x32 — тест на
такой копии упадёт на проверках a/b (мусор вместо сообщения).
"""
import json, sys, os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
CI = ROOT / "8080-5-CI-App"
IMG = Path(sys.argv[1]) if len(sys.argv) > 1 else \
    ROOT / "artifacts" / "coordinator" / "CPM_QUASIDISK_PACKED" / "cpm_packed.img"
REPORT_NAME = sys.argv[2] if len(sys.argv) > 2 else "unknown_cmd_report.json"
OUT = ROOT / "artifacts" / "coordinator" / "CPM_UNKNOWN_CMD_TEST"
OUT.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(CI))
os.chdir(str(ROOT))

from i8080_ci.headless_host import HeadlessHost
from modules.config import system_profiles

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
    buf = mrange(mem, base, n)
    return "".join(chr(c) for c in buf if 32 <= c < 127)

# ============ 1. Конфигурация + BOOT ============
print("=== 1. Конфигурация и BOOT ===")
config = {
    "system": {"name": "Micro-80 CP/M UnknownCmd", "cpu": "i8080", "clock_mhz": 1.78},
    "memory": {"regions": [
        {"type": "ram", "start": 0x0000, "end": 0xF7FF, "name": "RAM 62KB"},
        {"type": "rom", "start": 0xF800, "end": 0xFFFF, "name": "Monitor ROM",
         "file": "roms/micro80_monitor.bin"},
    ]},
    "devices": [
        {"type": "i8255", "name": "PPI", "base_port": 0x04, "port_invert": True},
        {"type": "keyboard8x8", "name": "Keyboard", "ppi_device": "PPI",
         "output_port": 0, "input_port": 1, "base_port": 0x10},
        {"type": "discrete_video", "name": "Video", "video_addr": 0xE800, "attr_addr": 0xE000,
         "chars_per_line": 64, "lines_per_screen": 32, "char_width": 6, "char_height": 8,
         "chargen_file": "roms/micro80_font.rom", "invert": True, "bit_reverse": True,
         "num_chars": 128, "base_port": 0x20},
    ],
}
system_profiles._external_profiles["micro80_cpm_unknown"] = {
    "name": "micro80_cpm_unknown",
    "description": "Micro-80 CP/M — поведение CCP при неизвестной команде",
    "config": config, "filepath": "",
}

host = HeadlessHost(project_root=str(ROOT))
(ROOT / "roms").mkdir(exist_ok=True)
if not (ROOT / "roms" / "micro80_font.rom").exists():
    (ROOT / "roms" / "micro80_font.rom").write_bytes(bytes([0x55]) * 1024)
if not (ROOT / "layouts" / "micro80.json").exists():
    (ROOT / "layouts").mkdir(exist_ok=True)
    (ROOT / "layouts" / "micro80.json").write_text(json.dumps({"default": "ascii"}), encoding="utf-8")

host.load_profile("micro80_cpm_unknown")
emu = host.emulator
mem = host.mem_data

img = IMG.read_bytes()
for i, b in enumerate(img[:0xF800]):
    mem[i] = b
emu.set_pc(0x0000)
emu.halted = False

print(f"  образ: {IMG}")
chk("образ: вектор JP DA00 @0", mget(mem, 0) == 0xC3 and mget(mem, 1) == 0x00 and mget(mem, 2) == 0xDA)
chk("образ: CCP@C400 non-zero", any(mget(mem, a) for a in range(0xC400, 0xC500)))

for _ in range(200000):
    emu.step()
txt0 = video_text(mem)
chk("boot: sign-on «*MikrO/80* CP/M 2.2» на экране", "*MikrO/80* CP/M 2.2" in txt0, txt0[:40])
chk("boot: PC работает (система не зависла на 0000h)", emu.pc not in (0x0000, 0x0001), f"PC={hex(emu.pc)}")

# ============ 2. Инъекция неизвестной команды «FOOBAR» ============
print("=== 2. Инъекция команды FOOBAR (состояние после readcom) и обработка CCP ===")
CMD = b"FOOBAR\r"
mem[0xC407] = len(CMD)                       # comlen (включая CR) — как оставляет BDOS 10
for i, b in enumerate(CMD):
    mem[0xC408 + i] = b
mem[0xC408 + len(CMD)] = 0                   # завершитель строки (comerr печатает до 0/пробела)
# comaddr@C488 в образе уже = C408 (combuf); staddr@C48A заполнит fillfcb
emu.set_reg_pair("SP", 0xCB69)               # стек CCP (LXI SP,CB69h главного цикла)
emu.set_pc(0xC763)                           # ccp0: точка после readcom (setdma/cselect/fillfcb/dispatch)
emu.halted = False
for _ in range(200000):
    emu.step()

txt1 = video_text(mem)
staddr = mrange(mem, 0xC48A, 2)
staddr_val = int.from_bytes(staddr, "little")

# a) staddr = адрес первого непробельного символа combuf (C408) — прямой признак фикса
chk("staddr@C48A:C48B == C408 (адрес первого непробельного символа)",
    staddr_val == 0xC408, f"staddr={staddr.hex(' ')} -> {hex(staddr_val)}")
# b) сообщение «FOOBAR?» на экране (comerr: команда + '?')
chk("на экране сообщение «FOOBAR?» (comerr)", "FOOBAR?" in txt1,
    "найдено" if "FOOBAR?" in txt1 else f"видео: {txt1[:80]!r}")
# c) CCP не упал в 0000h (иначе WBOOT-перезапуск); PC в зоне ожидания монитора или RAM
chk("CCP не упал (PC != 0000h, нет цикла WBOOT от падения в нулевой вектор)",
    emu.pc not in (0x0000, 0x0001), f"PC={hex(emu.pc)}")
# d) CCP вернулся в главный цикл: после сообщения снова промпт «A>»
pos_msg = txt1.find("FOOBAR?")
pos_prompt = txt1.rfind("A>")
chk("CCP вернулся к промпту «A>» после сообщения (jp ccp из comerr)",
    pos_msg >= 0 and pos_prompt > pos_msg, f"msg@{pos_msg}, prompt@{pos_prompt}")
# e) система цела: BDOS/BIOS на месте, образ не перезагружен в мусор
chk("система цела после обработки (BDOS@CC00, BIOS@DA00 non-zero)",
    any(mget(mem, a) for a in range(0xCC00, 0xCD00)) and any(mget(mem, a) for a in range(0xDA00, 0xDB00)))

# ============ Отчёт ============
passed = sum(1 for r in results if r["pass"])
total = len(results)
import hashlib
report = {
    "image": str(IMG),
    "image_sha256": hashlib.sha256(img).hexdigest(),
    "command_injected": CMD.decode().rstrip("\r"),
    "staddr_after": staddr.hex(" "),
    "video_tail": txt1[-120:],
    "pc_after": hex(emu.pc),
    "tests": results, "passed": passed, "total": total,
    "result": "PASS" if passed == total else "FAIL",
}
(OUT / REPORT_NAME).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\n=== RESULT: {passed}/{total} PASS ===  отчёт: {OUT / REPORT_NAME}")
print("UNKNOWN_CMD_RESULT", "PASS" if passed == total else "FAIL")
sys.exit(0 if passed == total else 1)