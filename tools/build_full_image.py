# -*- coding: utf-8 -*-
"""build_full_image.py — ПОЛНЫЙ образ CP/M 2.2 для квазидиска Микро-80 (8 банков × 64 КиБ = 512 КиБ).

Отличие от минимальной сборки (build_quasidisk.py, 64 КиБ, 10 программ):
  * все 13 доступных .COM-программ (добавлены ASM, POWER, BASIC — в 64К они не помещались);
  * образ занимает весь квазидиск: 8 банков по 64 КиБ (аппаратная модель из МПСиС №4 1984 /
    prokushev/micro-80-cpm: mem3 = 512 КиБ = 8 банков × 64 КиБ, порт 40H — маска выбора банка);
  * полная сборка ЗАМЕНЯЕТ минимальную на том же пути images/micro80_cpm_full.img.

Геометрия квазидиска (по описанию с GitHub / МПСиС №4):
  * банк — 64 КиБ ОЗУ, имитирует НГМД: 64 дорожки × 8 секторов × 128 байт;
  * порт 40H хранит маску выбора банка (0xFE→банк0 … 0x7F→банк7); при СТК-циклах
    основной ОЗУ блокируется, разрешается выбранный блок доп. памяти;
  * BIOS SETTRK вычисляет маску банка из номера дорожки, COMAD адресует сектор внутри банка.

Раскладка блока данных (штатный BIOS, bls=2048, ofs=6, 8×128Б на дорожку):
  * логический блок N (1-основанный, номер в карте каталога) → дорожка t = 6 + 2N;
  * банк = floor(t / 64) + 1; офсет внутри банка = (t mod 64) * 0x400; блок = 2048 Б = 2 дорожки;
  * блоки не пересекают границу банка (2N чётно, 57 нечётно — переходы t%64==63 не бывает).

Состав образа (512 КиБ = 8 × 64 КиБ):
  банк 0 — RAM-образ (boot0 копирует его в основную карту при сбросе):
           вектор JP DA00 @0, нулевая страница, CCP@C400, BDOS@CC00, BIOS@DA00, TERM@F500,
           каталог @1800 (13 записей + 51×0xE5), блоки данных 1..20 @2000..C3FF (до CCP);
  банк 1 — диск, дорожки 0..63: 0x0000-0x17FF = CCP+BDOS (источник WBOOT, дорожки 0-5),
           0x1800-0x1FFF = каталог (дорожки 6-7, идентичен банку 0),
           0x2000-0xFFFF = блоки данных 1..28 (дорожки 8..62);
  банк 2 — диск, дорожки 64..127: блоки данных 29..42 (офсеты 0x0000..0x6FFF),
           блоки 43..60 — свободный запас (нулевые);
  банк 3 — диск, дорожки 128..191: свободный запас (блоки 61..92, нулевые);
  банк 4 — диск, дорожки 192..255: свободный запас (блоки 93..124, нулевые);
  банк 5-7 — зарезервированы (доступны при патче BIOS на 2-байтный номер дорожки; см. отчёт).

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

# === Геометрия квазидиска ===
BANK = 0x10000          # 64 КиБ на банк
NBANKS = 8              # 8 банков = 512 КиБ
CAT = 0x1800            # каталог: дорожки 6-7 (офсет 0x1800)
DATA0 = 0x2000          # первый блок данных: дорожка 8
BLK = 2048              # размер блока данных (байт)
CCP_A = 0xC400
BDOS_A = 0xCC00
BIOS_A = 0xDA00
TERM_A = 0xF500

# 13 доступных программ (_ref_micro80/github/com/). Приоритет — исходные файлы образа
# (CH/DUMP/ROMDISK/PWRETOOL), затем прочие утилиты CP/M, затем крупные (ASM/POWER/BASIC).
PROGS = [
    ("CH", "COM", "ch.com"), ("DUMP", "COM", "dump.com"),
    ("ROMDISK", "COM", "romdisk.com"), ("PWRETOOL", "COM", "pwretool.com"),
    ("STAT", "COM", "stat.com"), ("PIP", "COM", "pip.com"),
    ("ED", "COM", "ed.com"), ("SUBMIT", "COM", "submit.com"),
    ("LOAD", "COM", "load.com"), ("ASM", "COM", "asm.com"),
    ("POWER", "COM", "power.com"), ("SYSGEN", "COM", "sysgen.com"),
    ("BASIC", "COM", "BASIC.COM"),
]
SYS = [("ccp", CCP_A), ("bdos", BDOS_A), ("bios", BIOS_A), ("term", TERM_A)]


def block_track(n: int) -> int:
    """1-основанный номер блока данных -> номер дорожки (BDOS bls=2048, ofs=6)."""
    return 6 + 2 * n


def block_bank(track: int) -> int:
    """Дорожка -> банк квазидиска (штатный SETTRK: банк = floor(track/64)+1)."""
    return track // 64 + 1


def block_offset(track: int) -> int:
    """Дорожка -> офсет внутри банка (COMAD: (track mod 64) * 0x400)."""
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


def build() -> bytearray:
    img = bytearray(NBANKS * BANK)

    def put(bank: int, addr: int, data: bytes):
        base = bank * BANK + addr
        img[base:base + len(data)] = data

    # === Банк 0: RAM-образ (копируется boot0 в основную карту) ===
    put(0, 0x0000, bytes([0xC3, 0x00, 0xDA]))            # вектор JP DA00 (BOOT)
    for name, addr in SYS:
        p = REF / "bin" / f"{name}.bin"
        if p.exists():
            put(0, addr, p.read_bytes())

    # Системная переменная EK_ADR @F75A = E800h — базовый адрес видеопамяти
    # (позиция курсора VT52-терминала/монитора). Инициализируется монитором при
    # первом выводе символа; предзаполняем, чтобы RAM-образ соответствовал
    # документированной карте памяти (иначе в образе было бы 0000).
    put(0, 0xF75A, bytes([0x00, 0xE8]))                  # EK_ADR = E800h (LE)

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
        # запись блока данных в дисковые банки по геометрии (банк/офсет из дорожки)
        for k, b in enumerate(blocks):
            t = block_track(b)
            put(block_bank(t), block_offset(t), blob[k * BLK:(k + 1) * BLK])
            # в банк 0 (RAM-образ) — последовательный офсет DATA0+(b-1)*BLK
            # (= PHAD flat-load-потока: (6+2b)*0x400 == DATA0+(b-1)*BLK для b<=20),
            # если блок помещается в регион данных до CCP@C400 (блоки 1..20)
            seq_ofs = DATA0 + (b - 1) * BLK
            if seq_ofs + BLK <= CCP_A:
                put(0, seq_ofs, blob[k * BLK:(k + 1) * BLK])
        next_block += nblocks
        rc = (len(blob) + 127) // 128
        rc13 = len(blob) % 128
        catalog += dir_entry(name8, ext, blocks, rc, rc13)
        added.append((name8, ext, len(blob), blocks, ""))

    # каталог: банк 0 и банк 1 (идентичен), пустые слоты 0xE5 (маркер конца для DIR CCP)
    cat_full = bytearray(CAT * 0 + 64 * 32)
    cat_full[:len(catalog)] = catalog
    n_used = len(catalog) // 32
    for i in range(n_used, 64):
        cat_full[i * 32] = 0xE5
    put(0, CAT, bytes(cat_full))
    put(1, CAT, bytes(cat_full))

    # === Банк 1: диск, дорожки 0-5 = CCP+BDOS (источник WBOOT) ===
    # WBOOT читает 44 записи (5632 Б) с дорожки 0 в RAM@C400: CCP@0x0000, BDOS@0x0800.
    put(1, 0x0000, (REF / "bin" / "ccp.bin").read_bytes())
    put(1, 0x0800, (REF / "bin" / "bdos.bin").read_bytes())

    return img, added, next_block - 1


def main():
    img, added, total_blocks = build()
    ip = ROOT / "images" / "micro80_cpm_full.img"
    ip.parent.mkdir(parents=True, exist_ok=True)
    ip.write_bytes(bytes(img))
    sha = hashlib.sha256(bytes(img)).hexdigest()

    tests = []

    def chk(name, ok, detail=""):
        tests.append({"check": name, "pass": bool(ok), "detail": str(detail)})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))

    print("=== СТРУКТУРА ПОЛНОГО ОБРАЗА ===")
    chk("размер 512 КиБ (8 × 64 КиБ)", len(img) == NBANKS * BANK, f"{len(img)} Б")
    chk("банк 0: вектор JP DA00 @0", img[0] == 0xC3 and img[1] == 0x00 and img[2] == 0xDA)
    chk("банк 0: система размещена (CCP/BDOS/BIOS/TERM)",
        all(any(img[a:a + 256]) for a in (CCP_A, BDOS_A, BIOS_A, TERM_A)))
    chk("банк 0: EK_ADR @F75A = E800 (базовый адрес видеопамяти)",
        img[0xF75A] == 0x00 and img[0xF75B] == 0xE8,
        f"F75A={img[0xF75A]:02X} F75B={img[0xF75B]:02X}")
    chk("все 13 программ в каталоге банка 0",
        all(any(n == a[0] for a in added if a[4] == "") for n in
            ("CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP", "ED", "SUBMIT", "LOAD", "ASM", "POWER", "SYSGEN", "BASIC")),
        f"{sum(1 for a in added if a[4] == '')} программ")
    chk("каталог банка 1 идентичен банку 0", bytes(img[BANK + CAT:BANK + CAT + 2048]) == bytes(img[CAT:CAT + 2048]))
    chk("пустые слоты каталога = 0xE5",
        all(img[CAT + i * 32] == 0xE5 for i in range(len([a for a in added if a[4] == ""]), 64)))
    chk("банк 1: WBOOT-регион CCP+BDOS @0x0000/0x0800",
        any(img[BANK + 0x0000:BANK + 0x0100]) and any(img[BANK + 0x0800:BANK + 0x0900]))

    # === Геометрическая сверка (round-trip): карты каталога -> банк/офсет -> байты .COM ===
    print("\n=== ГЕОМЕТРИЧЕСКАЯ СВЕРКА (round-trip блоков) ===")
    src_by_name = {n8: src for (n8, ext, src) in PROGS}
    rt_ok = True
    rt_checked = 0
    rt_detail = []
    for slot in range(64):
        e = bytes(img[CAT + slot * 32:CAT + slot * 32 + 32])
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
            data += img[BANK * bank + ofs:BANK * bank + ofs + BLK]
        if bytes(data[:len(orig)]) != orig:
            rt_ok = False
            rt_detail.append(name)
        rt_checked += 1
    chk("round-trip: данные блоков из банков == исходные .COM",
        rt_ok and rt_checked >= 13,
        f"сверено {rt_checked} программ" + (f"; расхождения: {rt_detail}" if rt_detail else ""))

    # === Функциональный тест (flat-load boot, как integration_smoke_test) ===
    print("\n=== ФУНКЦИОНАЛЬНЫЙ ТЕСТ (headless flat-load boot) ===")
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
        for i, b in enumerate(img[:0xF800]):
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
        chk("boot: sign-on «*MikrO/80* CP/M 2.2»", "*MikrO/80* CP/M 2.2" in txt0, txt0[:40])
        chk("boot: промпт «A>»", "A>" in txt0)
        # DIR — ждём «покоя» видео (DIR напечатал весь каталог и вернулся к промпту),
        # а не обрываемся на первом же имени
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
        dir_names = [nm for nm in ("CH", "DUMP", "ROMDISK", "PWRETOOL", "STAT", "PIP", "ED",
                                   "SUBMIT", "LOAD", "ASM", "POWER", "SYSGEN", "BASIC") if nm in txt_dir]
        chk("DIR: имена каталога на экране (>= 10 из 13)", len(dir_names) >= 10,
            f"{len(dir_names)} имён: {dir_names}")
    except Exception as e:
        chk("headless flat-load boot", False, f"{type(e).__name__}: {e}")

    # === Отчёт ===
    passed = sum(1 for t in tests if t["pass"])
    total = len(tests)
    report = {
        "image": str(ip), "sha256": sha, "size": len(img),
        "banks": NBANKS, "bank_size": BANK,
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
    print(f"образ: {ip}  {len(img)} Б  sha256={sha[:16]}...")
    print("FULL_IMAGE_RESULT", "PASS" if passed == total else "FAIL")
    sys.exit(0 if passed == total else 1)


if __name__ == "__main__":
    main()