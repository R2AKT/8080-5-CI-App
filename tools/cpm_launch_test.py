# -*- coding: utf-8 -*-
"""cpm_launch_test.py — проверка образа квазидиска: загрузка CP/M + чтение .COM через BDOS.

Проверяет ИСПРАВЛЕННЫЙ каталог (формат BDOS src/bdos/bdos.asm: b12=ex, b13=rc посл.записи,
b15=recnt, b16-31=карта блоков 1-основанные) через РЕАЛЬНУЮ загрузку системы и чтение файла:

  1. boot образа cpm_packed.img (плоская RAM-карта: адрес диска == адрес RAM;
     монитор ПЗУ F800-FFFF для консоли; PPI@0x04 + клавиатура + видео);
  2. sign-on «*MikrO/80* CP/M 2.2 / Recompiled in 8080-5 CI project» в видеопамяти;
  3. ЧТЕНИЕ CH.COM ЧЕРЕЗ BDOS (настоящая цепочка каталог→блок→данные):
       - BDOS 26 (set DMA) → буфер 0xB100;
       - BDOS 15 (open, FCB=0xB000 «CH.COM») → каталог найден, запись BDOS загружена в FCB;
       - проверка FCB: recnt(b15)=7 записей, карта(b16)=блок 1;
       - BDOS 20 (read seq) → запись 0 в DMA-буфер;
       - сверка буфера с байтами ch.com (C3 27 02 + «CHANGER wer. 1.3»).
  4. То же для STAT.COM (обобщение цепочки на второй файл).

Метод: после boot CPU в цикле монитора; перехватываем управление — ставим регистры
(C=номер функции, DE=параметр), стек (SP=0xB700, возврат на HLT@0xB7FF) и PC=CC00 (BDOS),
шагаем до HLT. Свободная область 0x8000-C3FF (данные образа до ~0x7E00, система C400+).
"""
import json, sys, os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
CI = ROOT / "8080-5-CI-App"
IMG = ROOT / "artifacts" / "coordinator" / "CPM_QUASIDISK_PACKED" / "cpm_packed.img"
OUT = ROOT / "artifacts" / "coordinator" / "CPM_LAUNCH_TEST"
OUT.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(CI))
os.chdir(str(ROOT))  # относительные пути roms/ резолвятся от CWD=ROOT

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
print("=== 1. Конфигурация (монитор+PPI+клавиатура+видео) и BOOT ===")
config = {
    "system": {"name": "Micro-80 CP/M Launch", "cpu": "i8080", "clock_mhz": 1.78},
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
system_profiles._external_profiles["micro80_cpm_launch"] = {
    "name": "micro80_cpm_launch",
    "description": "Микро-80 CP/M — загрузка и чтение .COM через BDOS",
    "config": config, "filepath": "",
}

host = HeadlessHost(project_root=str(ROOT))
(ROOT / "roms").mkdir(exist_ok=True)
if not (ROOT / "roms" / "micro80_font.rom").exists():
    (ROOT / "roms" / "micro80_font.rom").write_bytes(bytes([0x55]) * 1024)
if not (ROOT / "layouts" / "micro80.json").exists():
    (ROOT / "layouts").mkdir(exist_ok=True)
    (ROOT / "layouts" / "micro80.json").write_text(json.dumps({"default": "ascii"}), encoding="utf-8")

host.load_profile("micro80_cpm_launch")
emu = host.emulator
mem = host.mem_data

# Плоская загрузка образа: img[0:F800] в RAM по адресу 0 (монитор F800+ не трогаем)
img = IMG.read_bytes()
for i, b in enumerate(img[:0xF800]):
    mem[i] = b
emu.set_pc(0x0000)
emu.halted = False

print(f"  devices: {[(n, type(d).__name__) for n, d in host.system.devices.items()]}")
chk("монитор ПЗУ загружен (F800 != 0)", mget(mem, 0xF800) != 0, f"F800={mget(mem,0xF800):02x}")
chk("образ размещён (вектор JP DA00 @0)", mget(mem, 0) == 0xC3 and mget(mem, 1) == 0x00 and mget(mem, 2) == 0xDA)
chk("CCP/BDOS/BIOS/TERM на месте", all(any(mget(mem, a + k) for k in range(256)) for a in (0xC400, 0xCC00, 0xDA00, 0xF500)))

for _ in range(200000):
    emu.step()
chk("boot: CP/M запускается (PC работает)", emu.pc != 0x0000 and emu.pc != 0x0001, f"PC={hex(emu.pc)}")
txt0 = video_text(mem)
chk("sign-on «*MikrO/80* CP/M 2.2» на экране", "*MikrO/80* CP/M 2.2" in txt0, txt0[:50])
chk("sign-on «Recompiled in 8080-5 CI» на экране", "Recompiled in 8080-5 CI" in txt0,
    "найден" if "Recompiled" in txt0 else "нет")

# ============ 2. ЧТЕНИЕ CH.COM ЧЕРЕЗ BDOS ============
print("=== 2. Чтение CH.COM через BDOS (каталог→блок→данные) ===")
FCB = 0xB000        # FCB CH.COM (36 Б: 0-31 каталог + 32 nxtrec + 33-34 ranrec)
DMA = 0xB100        # DMA-буфер чтения
STACK = 0xB700      # стек для вызова BDOS
HALT = 0xB7FF       # stub возврата (HLT)
mem[HALT] = 0x76    # HLT

def bdos_call(C, DE):
    """Вызов BDOS (CC00) с регистром C=функция, DE=параметр; возврат на HLT@0xB7FF."""
    emu.set_reg("C", C)
    emu.set_reg_pair("DE", DE)
    emu.set_reg_pair("SP", STACK)
    mem[STACK] = HALT & 0xFF          # [SP] = адрес возврата (RET прочитает его)
    mem[STACK + 1] = (HALT >> 8) & 0xFF
    emu.set_pc(0xCC00)                # вход BDOS
    emu.halted = False
    for _ in range(300000):
        emu.step()
        if emu.halted or emu.pc == HALT:
            break
    return emu.get_reg("A")           # код возврата BDOS

# FCB «CH.COM»: drive=0, имя, ext; остальное заполнит BDOS при open
fcb = bytearray(36)
fcb[0] = 0x00                          # диск A
fcb[1:9] = b"CH      "
fcb[9:12] = b"COM"
fcb[32] = 0x00                         # nxtrec = 0
for i, b in enumerate(fcb):
    mem[FCB + i] = b

rc_dma = bdos_call(26, DMA)            # set DMA → 0xB100
rc_open = bdos_call(15, FCB)           # open CH.COM (поиск в каталоге)
fcb_after = mrange(mem, FCB, 32)
recnt = fcb_after[15]
blk0 = fcb_after[16]
chk("BDOS open CH.COM: возврат A=0 (найден в каталоге)", rc_open == 0, f"A={rc_open}")
chk("BDOS open: FCB.recnt(b15)=7 записей (829 Б)", recnt == 7, f"recnt={recnt}")
chk("BDOS open: FCB.map[0](b16)=блок 1", blk0 == 1, f"map0={blk0}")

bdos_call(26, DMA)   # re-set data DMA after open's directory read
rc_read = bdos_call(20, FCB)           # read sequential → запись 0 в DMA
buf = mrange(mem, DMA, 128)
ch_src = (ROOT / "_ref_micro80" / "github" / "com" / "ch.com").read_bytes()
chk("BDOS read seq: запись 0 = начало ch.com (JP 0227)", buf[0] == 0xC3 and buf[1] == 0x27 and buf[2] == 0x02,
    f"ba={buf[:6].hex(' ')}")
chk("BDOS read seq: баннер «CHANGER wer. 1.3» в буфере", b"CHANGER wer. 1.3" in buf,
    "найден" if b"CHANGER" in buf else "нет")
chk("BDOS read seq: буфер == ch.com[0:128]", buf == ch_src[:128],
    f"совпало {sum(1 for x,y in zip(buf, ch_src[:128]) if x==y)}/128 байт")

# ============ 3. ЧТЕНИЕ STAT.COM (обобщение) ============
print("=== 3. Чтение STAT.COM через BDOS ===")
fcb2 = bytearray(36)
fcb2[0] = 0x00
fcb2[1:9] = b"STAT    "
fcb2[9:12] = b"COM"
fcb2[32] = 0x00
for i, b in enumerate(fcb2):
    mem[FCB + i] = b
DMA2 = 0xB200
bdos_call(26, DMA2)
rc_open2 = bdos_call(15, FCB)
fcb2_after = mrange(mem, FCB, 32)
chk("BDOS open STAT.COM: A=0 (найден)", rc_open2 == 0, f"A={rc_open2}")
chk("BDOS open STAT: recnt=40 записей (5120 Б)", fcb2_after[15] == 40, f"recnt={fcb2_after[15]}")
chk("BDOS open STAT: map[0]=блок 5 (STAT блк 5-7)", fcb2_after[16] == 5, f"map0={fcb2_after[16]}")
bdos_call(26, DMA2)  # re-set data DMA after open's directory read
bdos_call(20, FCB)
buf2 = mrange(mem, DMA2, 128)
stat_src = (ROOT / "_ref_micro80" / "github" / "com" / "stat.com").read_bytes()
chk("BDOS read STAT: буфер == stat.com[0:128]", buf2 == stat_src[:128],
    f"совпало {sum(1 for x,y in zip(buf2, stat_src[:128]) if x==y)}/128 байт")

# ============ итог ============
passed = sum(1 for r in results if r["pass"])
total = len(results)
print(f"\n=== RESULT: {passed}/{total} PASS ===")
manifest = {"image": str(IMG), "results": results, "passed": passed, "total": total,
            "result": "PASS" if passed == total else "FAIL"}
(OUT / "launch_test_report.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
print(f"отчёт: {OUT / 'launch_test_report.json'}")
print("LAUNCH_RESULT", "PASS" if passed == total else "FAIL")
sys.exit(0 if passed == total else 1)