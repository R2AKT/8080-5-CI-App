# -*- coding: utf-8 -*-
"""build_full_image.py — поставка CP/M 2.2 для квазидиска Микро-80 (схема 2026-12-18).

Образ квазидиска РОВНО 256 КиБ (4 банка × 64 КиБ, дорожки 0–255, геометрия C1:
dks=123, ofs=6, bls=2048); RAM-образ базовой CP/M — ОТДЕЛЬНЫЙ артефакт
images/micro80_cpm_ram.img (64 КиБ). Банка RAM-образа внутри квазидиска НЕТ.

ДВА артефакта:
  * images/micro80_cpm_full.img — образ квазидиска, РОВНО 262144 Б (4 × 64 КиБ).
    Файл-банк k = дорожки 64k..64k+63. Штатный BIOS SETTRK мапит дорожку t в маску
    RLC^(1+floor(t/64)) от 0FE: дорожки 0–63→FD (драйвер-банк 1), 64–127→FB (банк 2),
    128–191→F7 (банк 3), 192–255→EF (банк 4); драйвер-банк 0 / маска FE при 256 КиБ
    не используется (загрузчик раскладывает файл-банки 0–3 в драйвер-банки 1–4).
      банк 0 (дорожки 0–63):   WBOOT CCP@0x0000 + BDOS@0x0800 (дорожки 0–5),
                               каталог @0x1800 (дорожки 6–7), данные block_track(n)=6+2N;
      банк 1 (дорожки 64–127): блоки данных 29..60;
      банк 2 (дорожки 128–191):блоки данных 61..92;
      банк 3 (дорожки 192–255):свободный запас (нули).
  * images/micro80_cpm_ram.img — RAM-образ базовой CP/M, 65536 Б: вектор JP DA00@0,
    CCP@C400, BDOS@CC00, BIOS@DA00, TERM@F500, EK_ADR@F75A=E800, каталог @1800
    (19 записей + 45×0xE5), блоки данных 1..20 @2000 (до CCP), ALV@DC07 и DPB dks=123
    @DB75. Доставляется в адреса CP/M напрямую: регион RAM профиля file= (плоская
    загрузка 8080-ci: первые 0xF800 байт в RAM, PC=0 → JP DA00 → BOOT → SETUP → CCP «A>»).

Раскладка блока данных (штатный BIOS, bls=2048, ofs=6, 8×128Б на дорожку):
  * логический блок N (1-основанный, номер в карте каталога) → дорожка t = 6 + 2N;
  * файл-банк = floor(t / 64); офсет внутри банка = (t mod 64) * 0x400; блок = 2048 Б = 2 дорожки;
  * блоки не пересекают границу банка (2N чётно — переход t%64==63 не встречается).

Состав — 19 программ (конфигурация C1): 13 базовых (CH/DUMP/ROMDISK/PWRETOOL/STAT/PIP/ED/
SUBMIT/LOAD/ASM/POWER/SYSGEN/BASIC) + DDT/M80/L80/LIB80/F80/FORLIB. 92 блока = 184 КиБ
≤ 246 КиБ (dks=123). Источник компонентов: prokushev/micro-80-cpm rev 58eef422 (bin/ + com/).

Отчёт: artifacts/coordinator/CPM_FULL_IMAGE/full_image_report.json.
Запуск: python tools/build_full_image.py [--root PATH]
"""
import json
import sys
import hashlib
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root

ROOT = resolve_root()
REF = ROOT / "_ref_micro80" / "github"
CI = ROOT
OUT = ROOT / "artifacts" / "coordinator" / "CPM_FULL_IMAGE"
OUT.mkdir(parents=True, exist_ok=True)

# === Геометрия квазидиска (C1) ===
BANK = 0x10000          # 64 КиБ на банк
NBANKS = 4              # образ квазидиска: 4 банка = 256 КиБ (дорожки 0–255)
CAT = 0x1800            # каталог: дорожки 6–7 (офсет 0x1800)
DATA0 = 0x2000          # первый блок данных: дорожка 8
BLK = 2048              # размер блока данных (байт)
DKS = 123               # число блоков данных в DPB (246 КиБ при bls=2048)
CCP_A = 0xC400
BDOS_A = 0xCC00
BIOS_A = 0xDA00
TERM_A = 0xF500

# 19 программ (конфигурация C1): 13 базовых + DDT/M80/L80/LIB80/F80/FORLIB.
# Приоритет — исходные файлы образа (CH/DUMP/ROMDISK/PWRETOOL), затем прочие утилиты
# CP/M, затем крупные (ASM/POWER/BASIC), затем Microsoft/Fortran (DDT/M80/L80/LIB80/F80/FORLIB).
PROGS = [
    ("CH", "COM", "ch.com"), ("DUMP", "COM", "dump.com"),
    ("ROMDISK", "COM", "romdisk.com"), ("PWRETOOL", "COM", "pwretool.com"),
    ("STAT", "COM", "stat.com"), ("PIP", "COM", "pip.com"),
    ("ED", "COM", "ed.com"), ("SUBMIT", "COM", "submit.com"),
    ("LOAD", "COM", "load.com"), ("ASM", "COM", "asm.com"),
    ("POWER", "COM", "power.com"), ("SYSGEN", "COM", "sysgen.com"),
    ("BASIC", "COM", "BASIC.COM"),
    # === Конфигурация C1 (ветка main): DDT — отладчик CP/M 2.2; M80/L80/LIB80 —
    # Microsoft MACRO-80 / LINK-80 / LIB-80 v3.44; F80+FORLIB — Microsoft FORTRAN-80 v3.44.
    ("DDT", "COM", "DDT.COM"), ("M80", "COM", "M80.COM"), ("L80", "COM", "L80.COM"),
    ("LIB80", "COM", "LIB80.COM"), ("F80", "COM", "F80.COM"), ("FORLIB", "REL", "FORLIB.REL"),
]
SYS = [("ccp", CCP_A), ("bdos", BDOS_A), ("bios", BIOS_A), ("term", TERM_A)]
EXPECTED_NAMES = ["CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP", "ED", "SUBMIT",
                  "LOAD", "ASM", "POWER", "SYSGEN", "BASIC",
                  "DDT", "M80", "L80", "LIB80", "F80", "FORLIB"]


def block_track(n: int) -> int:
    """1-основанный номер блока данных -> номер дорожки (BDOS bls=2048, ofs=6)."""
    return 6 + 2 * n


def block_bank(track: int) -> int:
    """Дорожка -> файл-банк образа квазидиска (файл-банк k = дорожки 64k..64k+63)."""
    return track // 64


def block_offset(track: int) -> int:
    """Дорожка -> офсет внутри файл-банка (COMAD: (track mod 64) * 0x400)."""
    return (track % 64) * 0x400


def dir_entry(name8: str, ext: str, blocks: list, rc: int, rc13: int) -> bytes:
    """Каталожная запись 32 Б по формату BDOS (src/bdos/bdos.asm):
    b0=user(0/E5), b1-8=имя, b9-11=ext, b12=ex, b13=байтов в посл. записи,
    b14=системное(0), b15=число записей 128Б, b16-31=карта блоков (1-основанные, 0=не аллок)."""
    e = bytearray(32)
    e[0] = 0x00
    e[1:9] = name8.ljust(8)[:8].encode("ascii")
    e[9:12] = ext.ljust(3)[:3].encode("ascii")
    e[12] = 0x00
    e[13] = rc13 & 0xFF
    e[14] = 0x00
    e[15] = rc & 0xFF
    for k, b in enumerate(blocks[:16]):
        e[16 + k] = b & 0xFF
    return bytes(e)


def build():
    """Собрать пару артефактов. Возврат (disk, ram, added, total_blocks):
    disk — образ квазидиска 256 КиБ (4 банка); ram — RAM-образ 64 КиБ."""
    disk = bytearray(NBANKS * BANK)
    ram = bytearray(BANK)

    def dput(bank: int, addr: int, data: bytes):
        base = bank * BANK + addr
        disk[base:base + len(data)] = data

    def rput(addr: int, data: bytes):
        ram[addr:addr + len(data)] = data

    # === RAM-образ: вектор сброса + система + EK_ADR ===
    rput(0x0000, bytes([0xC3, 0x00, 0xDA]))            # вектор JP DA00 (BOOT)
    for name, addr in SYS:
        p = REF / "bin" / f"{name}.bin"
        if p.exists():
            rput(addr, p.read_bytes())
    # Системная переменная EK_ADR @F75A = E800h — базовый адрес видеопамяти (позиция
    # курсора VT52). Инициализируется монитором при первом выводе символа; предзаполняем,
    # чтобы RAM-образ соответствовал документированной карте памяти (иначе было бы 0000).
    rput(0xF75A, bytes([0x00, 0xE8]))                  # EK_ADR = E800h (LE)

    # === Пакующая аллокация блоков (последовательно от блока 1, без дублей) ===
    next_block = 1
    catalog = bytearray()
    added = []
    for (name8, ext, src) in PROGS:
        p = REF / "com" / src
        if not p.exists():
            added.append((name8, ext, 0, [], "нет файла " + src))
            continue
        blob = p.read_bytes()
        nblocks = (len(blob) + BLK - 1) // BLK
        blocks = list(range(next_block, next_block + nblocks))
        for k, b in enumerate(blocks):
            t = block_track(b)
            # Образ квазидиска: файл-банк/офсет из дорожки (банк = floor(t/64))
            dput(block_bank(t), block_offset(t), blob[k * BLK:(k + 1) * BLK])
            # RAM-образ: последовательный офсет DATA0+(b-1)*BLK, если блок помещается
            # в регион данных до CCP@C400 (блоки 1..20: (= PHAD flat-load-потока)).
            seq_ofs = DATA0 + (b - 1) * BLK
            if seq_ofs + BLK <= CCP_A:
                rput(seq_ofs, blob[k * BLK:(k + 1) * BLK])
        next_block += nblocks
        rc = (len(blob) + 127) // 128
        rc13 = len(blob) % 128
        catalog += dir_entry(name8, ext, blocks, rc, rc13)
        added.append((name8, ext, len(blob), blocks, ""))

    # Каталог: RAM-образ и банк 0 квазидиска (идентичны), пустые слоты 0xE5 (конец для DIR)
    cat_full = bytearray(64 * 32)
    cat_full[:len(catalog)] = catalog
    n_used = len(catalog) // 32
    for i in range(n_used, 64):
        cat_full[i * 32] = 0xE5
    rput(CAT, bytes(cat_full))
    dput(0, CAT, bytes(cat_full))

    # === RAM-образ: ALV + патч DPB — ИСПРАВЛЕНИЕ краша ED (WP1) ===
    # bios.bin от DRI comes с неинициализированным ALV (все 0xFF): BDOS считает весь диск
    # занятым и возвращает «DISK OR DIRECTORY FULL» при создании любого файла (ED при старте).
    # Здесь ALV заполняется по фактически занятым блокам каталога; DPB dks=123 (вариант A).
    als = (DKS + 7) // 8                        # 16 байт = 128 бит (покрыто 123 блока)
    alv = bytearray(als)
    for a in added:
        if a[4] == "":                          # не пропущенная программа
            for b in a[3]:                      # её блоки (1-основанные)
                if b < DKS:
                    alv[b // 8] |= (1 << (b % 8))
    rput(0xDC07, bytes(alv))                    # ALV по указателю DPH.alv = DC07 (RAM-образ)
    rput(0xDB75, bytes([0x7A, 0x00]))           # DPB[5:7] = dks-1 = 122 = 0x007A (было 0x00FC)

    # === Банк 0 квазидиска: WBOOT-регион CCP+BDOS @0x0000/0x0800 (дорожки 0–5) ===
    # WBOOT читает 44 записи (5632 Б) с дорожки 0 в RAM@C400: CCP@0x0000, BDOS@0x0800.
    dput(0, 0x0000, (REF / "bin" / "ccp.bin").read_bytes())
    dput(0, 0x0800, (REF / "bin" / "bdos.bin").read_bytes())

    return bytes(disk), bytes(ram), added, next_block - 1


def main():
    disk, ram, added, total_blocks = build()
    ip = ROOT / "images" / "micro80_cpm_full.img"
    rap = ROOT / "images" / "micro80_cpm_ram.img"
    ip.parent.mkdir(parents=True, exist_ok=True)
    ip.write_bytes(disk)
    rap.write_bytes(ram)
    sha = hashlib.sha256(disk).hexdigest()
    ram_sha = hashlib.sha256(ram).hexdigest()

    tests = []

    def chk(name, ok, detail=""):
        tests.append({"check": name, "pass": bool(ok), "detail": str(detail)})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    print("=== СТРУКТУРА: образ квазидиска 256 КиБ + отдельный RAM-образ ===")
    chk("образ квазидиска: размер РОВНО 262144 Б (4 банка × 64 КиБ)", len(disk) == NBANKS * BANK,
        f"{len(disk)} Б")
    chk("RAM-образ: отдельный файл, размер 65536 Б", len(ram) == BANK, f"{len(ram)} Б")
    chk("RAM-образ: вектор JP DA00 @0", ram[0] == 0xC3 and ram[1] == 0x00 and ram[2] == 0xDA)
    chk("RAM-образ: система размещена (CCP/BDOS/BIOS/TERM не нули)",
        all(any(ram[a:a + 256]) for a in (CCP_A, BDOS_A, BIOS_A, TERM_A)))
    chk("RAM-образ: EK_ADR @F75A = E800 (позиция курсора VT52)",
        ram[0xF75A] == 0x00 and ram[0xF75B] == 0xE8,
        f"F75A={ram[0xF75A]:02X} F75B={ram[0xF75B]:02X}")
    chk("RAM-образ: ALV != все 0xFF (корень краша ED устранён)", any(b != 0xFF for b in ram[0xDC07:0xDC17]))
    chk("RAM-образ: DPB dks=123 (dks-1=0x7A @DB75-76)", ram[0xDB75] == 0x7A and ram[0xDB76] == 0x00,
        f"DB75={ram[0xDB75]:02X} DB76={ram[0xDB76]:02X}")

    # ALV ⊇ блоки каталога
    alv_img = ram[0xDC07:0xDC07 + 16]
    alv_marked = set()
    for i in range(16):
        for bit in range(8):
            if (alv_img[i] >> bit) & 1:
                alv_marked.add(i * 8 + bit)
    cat_used = set()
    for slot in range(64):
        e = ram[CAT + slot * 32:CAT + slot * 32 + 32]
        if e[0] == 0xE5:
            continue
        for k in range(16):
            if e[16 + k]:
                cat_used.add(e[16 + k])
    chk("RAM-образ: ALV помечает все блоки каталога (ALV ⊇ каталог)", cat_used <= alv_marked,
        f"каталог={len(cat_used)} блк, ALV={len(alv_marked)} блк")
    chk("RAM-образ: ALV оставляет свободные блоки (не переполнен)", 0 < len(alv_marked) < DKS,
        f"занято {len(alv_marked)} из {DKS} блоков")

    chk(f"все 19 программ в каталоге банка 0 квазидиска (13 базовых + 6 C1)",
        all(any(n == a[0] for a in added if a[4] == "") for n in EXPECTED_NAMES),
        f"{sum(1 for a in added if a[4] == '')} программ")
    chk("банк 0 квазидиска: WBOOT-регион CCP+BDOS @0x0000/0x0800 (дорожки 0–5)",
        any(disk[0x0000:0x0100]) and any(disk[0x0800:0x0900]))
    chk("банк 0 квазидиска: каталог @0x1800 идентичен RAM-образу",
        disk[CAT:CAT + 2048] == ram[CAT:CAT + 2048])
    chk("пустые слоты каталога = 0xE5",
        all(disk[CAT + i * 32] == 0xE5 for i in range(len([a for a in added if a[4] == ""]), 64)))
    chk("банки 1–2 квазидиска: блоки данных не нули (@0x0000)",
        any(disk[BANK + 0x0000:BANK + 0x0100]) and any(disk[2 * BANK + 0x0000:2 * BANK + 0x0100]))
    chk("банк 3 квазидиска: свободный запас (нули @0x0000/0x2000)",
        all(disk[3 * BANK + a] == 0 for a in (0x0000, 0x2000, 0xF800)))

    # === Геометрическая сверка (round-trip): карты каталога -> банк/офсет -> байты .COM ===
    print("\n=== ГЕОМЕТРИЧЕСКАЯ СВЕРКА (round-trip блоков из банков квазидиска) ===")
    src_by_name = {n8: src for (n8, ext, src) in PROGS}
    rt_ok = True
    rt_checked = 0
    rt_detail = []
    for slot in range(64):
        e = disk[CAT + slot * 32:CAT + slot * 32 + 32]
        if e[0] == 0xE5:
            continue
        name = e[1:9].decode("ascii").strip()
        blocks = [e[16 + k] for k in range(16) if e[16 + k] != 0]
        if not blocks or name not in src_by_name:
            continue
        f = REF / "com" / src_by_name[name]
        if not f.exists():
            continue
        orig = f.read_bytes()
        data = bytearray()
        for b in blocks:
            t = block_track(b)
            bank = block_bank(t)
            ofs = block_offset(t)
            data += disk[BANK * bank + ofs:BANK * bank + ofs + BLK]
        if bytes(data[:len(orig)]) != orig:
            rt_ok = False
            rt_detail.append(name)
        rt_checked += 1
    chk("round-trip: данные блоков из банков == исходные .COM",
        rt_ok and rt_checked >= 19,
        f"сверено {rt_checked} программ" + (f"; расхождения: {rt_detail}" if rt_detail else ""))

    # === Функциональный тест (headless flat-load boot RAM-образа) ===
    print("\n=== ФУНКЦИОНАЛЬНЫЙ ТЕСТ (headless flat-load boot RAM-образа) ===")
    try:
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, str(CI))
        from i8080_ci.headless_host import HeadlessHost
        from modules.config import system_profiles
        (ROOT / "roms").mkdir(exist_ok=True)
        if not (ROOT / "roms" / "micro80_font.rom").exists():
            (ROOT / "roms" / "micro80_font.rom").write_bytes(bytes([0x55]) * 1024)
        if not (ROOT / "layouts" / "micro80.json").exists():
            (ROOT / "layouts").mkdir(exist_ok=True)
            (ROOT / "layouts" / "micro80.json").write_text(json.dumps({"default": "ascii"}), encoding="utf-8")
        import tomllib
        toml = tomllib.loads((ROOT / "profiles" / "micro80_cpm_full.toml").read_text(encoding="utf-8"))
        config = toml["profiles"]["micro80_cpm_full"]
        system_profiles._external_profiles["micro80_cpm_full"] = {
            "name": "micro80_cpm_full", "description": "полный образ CP/M", "config": config, "filepath": ""}
        host = HeadlessHost(project_root=str(ROOT))
        host.load_profile("micro80_cpm_full")
        emu = host.emulator
        mem = host.mem_data
        # Плоская загрузка RAM-образа в основную RAM (PC=0 → вектор JP DA00).
        for i, b in enumerate(ram[:0xF800]):
            mem[i] = b
        emu.set_pc(0x0000)
        emu.halted = False

        def video_text(n=0x1000, base=0xE800):
            return "".join(chr(mem.get(base + i, 0)) for i in range(n) if 32 <= mem.get(base + i, 0) < 127)

        for _ in range(15):
            for _ in range(20000):
                emu.step()
            if "A>" in video_text():
                break
        txt0 = video_text()
        chk("boot RAM-образа: sign-on «*MikrO/80* CP/M 2.2»", "*MikrO/80* CP/M 2.2" in txt0, txt0[:40])
        chk("boot RAM-образа: промпт «A>»", "A>" in txt0)
        # DIR — ждём «покоя» видео (DIR напечатал весь каталог и вернулся к промпту).
        mem[0xC488] = 0x08
        mem[0xC489] = 0xC4
        mem[0xC407] = 3
        for i, b in enumerate(b"DIR"):
            mem[0xC408 + i] = b
        mem[0xC40B] = 0
        emu.set_reg_pair("SP", 0xCB69)
        emu.set_pc(0xC763)
        emu.halted = False
        last = None
        stable = 0
        for _ in range(20):
            for _ in range(20000):
                emu.step()
            txt = video_text()
            if txt == last:
                stable += 1
                if stable >= 2 and "A>" in txt:
                    break
            else:
                stable = 0
            last = txt
        txt_dir = video_text()
        dir_names = [nm for nm in EXPECTED_NAMES if nm in txt_dir]
        chk("DIR: имена каталога на экране (>= 10 из 19)", len(dir_names) >= 10,
            f"{len(dir_names)} имён: {dir_names}")
    except Exception as e:
        chk("headless flat-load boot RAM-образа", False, f"{type(e).__name__}: {e}")

    # === Manifest поставки (images/micro80_cpm_full.manifest.json) ===
    manifest = {
        "image": "images/micro80_cpm_full.img",
        "image_sha256": sha,
        "size": len(disk),
        "ram_image": "images/micro80_cpm_ram.img",
        "ram_image_sha256": ram_sha,
        "ram_image_size": len(ram),
        "source": ("tools/build_full_image.py (схема 2026-12-18): образ квазидиска РОВНО "
                   "256 КиБ (4 файла-банка × 64 КиБ, дорожки 0-255, геометрия C1 "
                   "dks=123/ofs=6/bls=2048, 19 программ) + отдельный RAM-образ "
                   "micro80_cpm_ram.img (64 КиБ); компоненты _ref_micro80/github "
                   "(prokushev/micro-80-cpm rev 58eef422 + C1: DDT/M80/L80/LIB80/F80/FORLIB)"),
        "banks": {
            "count": NBANKS,
            "bank_size": BANK,
            "file_bank_0": ("дорожки 0-63: WBOOT CCP@0x0000 + BDOS@0x0800 (дорожки 0-5), "
                            "каталог @0x1800 (дорожки 6-7), блоки данных 1..28"),
            "file_bank_1": "дорожки 64-127: блоки данных 29..60",
            "file_bank_2": "дорожки 128-191: блоки данных 61..92",
            "file_bank_3": "дорожки 192-255: свободный запас (нули)",
            "driver_mapping": ("загрузчик quasi_disk.load_image_file: файл-банк i -> драйвер-банк i+1 "
                               "(SETTRK: дорожки 0-63->FD/банк 1, 64-127->FB/банк 2, 128-191->F7/банк 3, "
                               "192-255->EF/банк 4; драйвер-банк 0 / маска FE при 256 КиБ не используется)"),
        },
        "geometry": {
            "dks": DKS, "ofs": 6, "bls": BLK,
            "block_track": "t = 6 + 2N (1-основанный номер блока N)",
            "file_bank": "floor(t / 64)",
            "offset": "(t mod 64) × 0x400",
        },
        "programs": [
            {"name": f"{a[0]}.{a[1]}", "size": a[2],
             "rc": (a[2] + 127) // 128, "blocks": a[3]}
            for a in added if a[4] == ""
        ],
        "catalog_note": ("каталог @1800 (RAM-образ и файл-банк 0 квазидиска, идентичны) в формате BDOS "
                         "(prokushev CP/M 2.2): EX@12, RC@15 (число 128-байтных записей = ceil(size/128)), "
                         "карта блоков @16-31; пустые слоты = 0xE5 (конец для DIR); ALV @DC07 (RAM-образ) "
                         "по блокам каталога; DPB dks=123 @DB75 (фикс краша ED)."),
        "synced": "2026-12-18",
    }
    (ROOT / "images" / "micro80_cpm_full.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # === Отчёт ===
    passed = sum(1 for t in tests if t["pass"])
    total = len(tests)
    report = {
        "disk_image": str(ip), "disk_sha256": sha, "disk_size": len(disk),
        "ram_image": str(rap), "ram_sha256": ram_sha, "ram_size": len(ram),
        "banks": NBANKS, "bank_size": BANK, "geometry": {"dks": DKS, "ofs": 6, "bls": BLK,
        "block_track": "6+2N", "file_bank": "floor(track/64)", "offset": "(track mod 64)*0x400"},
        "total_data_blocks": total_blocks,
        "catalog": [{"name": f"{a[0]}.{a[1]}", "size": a[2], "blocks": a[3]}
                    for a in added if a[4] == ""],
        "skipped": [{"name": a[0], "reason": a[4]} for a in added if a[4] != ""],
        "tests": tests, "passed": passed, "total": total,
        "result": "PASS" if passed == total else "FAIL",
    }
    (OUT / "full_image_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"\n=== RESULT: {passed}/{total} PASS ===")
    print(f"образ квазидиска: {ip}  {len(disk)} Б  sha256={sha[:16]}...")
    print(f"RAM-образ:        {rap}  {len(ram)} Б  sha256={ram_sha[:16]}...")
    print("FULL_IMAGE_RESULT", "PASS" if passed == total else "FAIL")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()