# -*- coding: utf-8 -*-
"""Боевая верификация конвертации исходников CP/M в мнемоники Intel 8080.

Проверяет (набор инструментов 8080-ci из 8080-5-CI-App репозитория):
  1. Ассемблер (assemble8080): сборка 4 преобразованных исходников
     _ref_micro80/github/src — 6 вариантов (bios DA00/DB00, monterm,
     vt52term F500/F600, comheader). Преобразования под особенности 8080-ci
     документированы в коде (см. transform_* ниже).
  2. Побайтовое сравнение с _ref_micro80/github/bin: после пересборки bin/ из
     конвертированных исходников (tools/rebuild_bins_from_intel.py) все 5 вариантов
     побайтово идентичны бинам; bios содержит HELLO верхним регистром (намеренное
     изменение: верхний регистр для английской кодировки на Микро-80). Режим "hello"
     для bios допускает и побайтовое совпадение, и отличие только регистром HELLO.
  3. Спот-проверки остальных инструментов набора:
     дизассемблер (I8080Disassembler) на monterm/vt52term/bios,
     эмулятор + трассировка (HeadlessHost/I8080Emulator) на синтетической
     программе с преобразованными мнемониками,
     линковщик (assemble8080.linker) на двух модулях в CP/M-стиле.

Запуск:  python tools\\verify_intel_conversion.py [--asw]
  --asw  дополнительно перекрёстная сборка тулчейном asw+p2bin канонического
        клона (путь через переменную окружения ASW_TOOLS или по умолчанию
        кандидаты относительно корня проекта (micro-80-cpm/tools)); если инструмент не найден —
        перекрёстная проверка пропускается.

Код возврата: 0 = PASS, 1 = FAIL.
"""
import sys, os, re, tempfile, shutil

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# --- пути репозитория (скрипт лежит в tools/) ---
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root(default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # --root > CPM_ROOT > каталог скрипта
CI_APP = os.path.join(ROOT, "8080-5-CI-App")
if CI_APP not in sys.path:
    sys.path.insert(0, CI_APP)

from assemble8080 import assemble                                    # noqa: E402
from assemble8080.objfile import obj_from_asm_result, save_obj       # noqa: E402
from assemble8080.linker import link_from_script                     # noqa: E402
from i8080_ci.disassembler import I8080Disassembler                  # noqa: E402

REPO_SRC = os.path.join(ROOT, "_ref_micro80", "github", "src")
REPO_INC = os.path.join(ROOT, "_ref_micro80", "github", "inc")
REPO_BIN = os.path.join(ROOT, "_ref_micro80", "github", "bin")

failures = 0

def check(name, cond, extra=""):
    global failures
    print(f"  [{'OK' if cond else 'FAIL'}] {name}" + (f"  ({extra})" if extra else ""))
    if not cond:
        failures += 1

def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()

# ================= преобразования под особенности 8080-ci =================

def transform_cfg(text, overrides):
    """cfg.inc для 8080-ci: обёртки ifndef X/endif -> простой EQU (IFNDEF не
    поддержан препроцессором 8080-ci); применяются override-адреса вариантов."""
    out_lines = []
    for line in text.splitlines():
        s = line.strip()
        if re.match(r"(?i)^ifndef\s+\w+$", s):
            continue
        if re.match(r"(?i)^endif$", s):
            continue
        out_lines.append(line)
    out = "\n".join(out_lines) + "\n"
    for sym, val in overrides.items():
        out2 = re.sub(rf"(?im)^({sym}\s+EQU\s+)0[0-9A-Fa-f]{{4}}H", rf"\g<1>{val}", out)
        if out2 == out:
            raise RuntimeError(f"override {sym}={val}: строка EQU не найдена")
        out = out2
    return out

def parse_cfg_equs(cfg_text):
    """Пары SYMBOL EQU value из cfg.inc (H/B/Q/O/dec)."""
    vals = {}
    for m in re.finditer(r"(?im)^\s*([A-Za-z_]\w*)\s+EQU\s+([^\s;]+)", cfg_text):
        name, v = m.group(1).upper(), m.group(2)
        try:
            if v[-1] in "hH":
                vals[name] = int(v[:-1], 16)
            elif v[-1] in "bB":
                vals[name] = int(v[:-1], 2)
            elif v[-1] in "qQoO":
                vals[name] = int(v[:-1], 8)
            else:
                vals[name] = int(v, 0)
        except ValueError:
            pass
    return vals

def eval_cfg_cond(cond, equs):
    """Вычислить условие IF по EQU из cfg (символ, символ=число/символ)."""
    cond = cond.strip()
    m = re.match(r"^([A-Za-z_]\w*)\s*(={1,2}|!=|<=|>=|<|>)\s*"
                 r"([A-Za-z_]\w*|[0-9][0-9A-Fa-f]*[hH]|[01]+[bB]|\d+)$", cond)
    if m:
        def val_of(tok):
            if tok.upper() in equs:
                return equs[tok.upper()]
            if tok[-1] in "hH":
                return int(tok[:-1], 16)
            if tok[-1] in "bB":
                return int(tok[:-1], 2)
            return int(tok, 0)
        left, op, right = val_of(m.group(1)), m.group(2), val_of(m.group(3))
        if op == "=":
            op = "=="
        return 1 if eval(f"({left}{op}{right})") else 0
    m = re.match(r"^([A-Za-z_]\w*)$", cond)
    if m:
        return 1 if equs.get(m.group(1).upper(), 0) else 0
    raise ValueError(f"не могу вычислить условие: {cond}")

def transform_if_conditions(text, equs):
    """Символьные условия IF подставляются литералами: препроцессор 8080-ci не
    знает EQU-символов ассемблера (if BIOS_HELLO иначе выродилось бы в if 0)."""
    def _repl(m):
        indent, cond = m.group(1), m.group(2).strip()
        if not re.search(r"[A-Za-z_]", cond):
            return m.group(0)
        val = eval_cfg_cond(cond, equs)
        return (f"{indent}; [8080-ci] условие «{cond}» подставлено литералом "
                f"(EQU из cfg.inc: {cond} -> {val})\n"
                f"{indent}if      {val}\n")
    return re.sub(r"(?m)^([ \t]*)if[ \t]+(.+?)[ \t]*$", _repl, text)

DISK_BLOCK = """\
; --- Структуры диска 0 для Микро-80 (эквивалент disks/diskdef/endef из dskdef.mac) ---
;     dskdef.mac использует asw-специфичные set/rept/exitm, недоступные в 8080-ci,
;     поэтому данные расписаны прямо. Параметры те же, что в исходном diskdef:
;     diskdef 0, FSC=1, LSC=8, SKF=1, BLS=2048, DKS=253, DIR=64, CKS=32, OFS=6
;     sectors = LSC-FSC+1 = 8;  blkshf = log2(2048/128) = 4;  blkmsk = 0Fh;
;     extmsk = 01h (блок 2КБ = 2 экстента);  als = ceil(253/8) = 32;  css = 32/4 = 8;
;     вектор резерва каталога (64 записи по 64 на блок) = 8000h.
        DPBASE:
DPE_0:          DW      XLT_0,0000H        ; таблица преобразования + scratch
                DW      0000H,0000H        ; scratch area
                DW      DIRBUF,DPB_0       ; буфер каталога + блок параметров
                DW      CSV_0,ALV_0        ; вектор контроля + вектор распределения
DPB_0:          DW      0008H              ; секторов на дорожку (LSC-FSC+1)
                DB      04H                ; сдвиг блока (2048/128 = 16 -> 4)
                DB      0FH                ; маска блока (16-1)
                DB      01H                ; маска экстентов (2КБ-блок)
                DW      00FCH              ; размер диска - 1 (253-1 = 252)
                DW      003FH              ; максимум записей каталога - 1 (64-1)
                DB      80H                ; вектор резерва каталога, байт 0
                DB      00H                ; вектор резерва каталога, байт 1
                DW      0008H              ; размер контроля (32/4 = 8)
                DW      0006H              ; смещение (6 дорожек под систему)
XLT_0:          DB      01H,02H,03H,04H,05H,06H,07H,08H  ; преобразование сектора (skf=1)
DIRBUF:         DS      128                ; буфер доступа к каталогу
ALV_0:          DS      32                 ; вектор распределения (253 блока)
CSV_0:          DS      8                  ; вектор контроля (32/4)"""

def transform_bios(text):
    """bios.asm для 8080-ci: раскрываем dskdef-макросы (asw set/rept/exitm)."""
    new, n = re.subn(r"(?ism)^\s*disks\s+DISKSN\s*$.*?^\s*endef\s*$",
                     DISK_BLOCK, text, count=1)
    if n != 1:
        raise RuntimeError("блок disks/diskdef/endef не найден")
    new, n = re.subn(r"(?im)^\s*INCLUDE\s+dskdef\.mac\s*$",
                     "        ;       INCLUDE dskdef.mac — asw-макросы; структуры диска\n"
                     "        ;       раскрыты ниже явными DW/DB/DS (преобразование для 8080-ci)",
                     new, count=1)
    if n != 1:
        raise RuntimeError("INCLUDE dskdef.mac не найден")
    return new

def transform_comheader(text, payload):
    """comheader.asm для 8080-ci: BINCLUDE -> DB-вставка payload. Hex-байты —
    с ведущим нулём (0C3H): 8080-ci требует ведущую цифру в hex с суффиксом H."""
    lines = []
    for i in range(0, len(payload), 8):
        chunk = payload[i:i+8]
        lines.append("        DB      " + ",".join(f"{b:03X}H" for b in chunk))
    embed = ('        ; BINCLUDE "BIN.BIN" — в 8080-ci нет BINCLUDE; payload встроен через DB:\n'
             + "\n".join(lines))
    new, n = re.subn(r'(?im)^\s*BINCLUDE\s+"BIN\.BIN"[^\n]*$', embed, text, count=1)
    if n != 1:
        raise RuntimeError('BINCLUDE "BIN.BIN" не найден')
    return new

# ================= 1-2. Сборка вариантов и сравнение =================

def build_and_compare(workdir, do_asw):
    global failures
    cfg_default = read(os.path.join(REPO_INC, "cfg.inc"))
    syscalls = read(os.path.join(REPO_INC, "syscalls.inc"))
    vt52inc_path = os.path.join(REPO_INC, "vt52term.inc")
    if not os.path.exists(vt52inc_path):
        print(f"  [FAIL] отсутствует {vt52inc_path} (нужен для INCLUDE в bios.asm)")
        return None, 1
    vt52inc = read(vt52inc_path)

    sources = {
        "bios": read(os.path.join(REPO_SRC, "bios", "bios.asm")),
        "monterm": read(os.path.join(REPO_SRC, "monterm", "monterm.asm")),
        "vt52term": read(os.path.join(REPO_SRC, "vt52term", "vt52term.asm")),
        "comheader": read(os.path.join(REPO_SRC, "comheader", "comheader.asm")),
    }
    # payload для comheader: любой небольшой бинарник из bin (BIN.BIN в asw-мире)
    com_payload = None
    for cand in ("bin.bin", "monterm.bin"):
        p = os.path.join(REPO_BIN, cand)
        if os.path.exists(p):
            com_payload = open(p, "rb").read()
            break
    if com_payload is None:
        com_payload = bytes([0xC3, 0x00, 0x01, 0x76])  # JMP 0100; HLT — минимальный .COM

    variants = [
        # (имя, ключ исходника, overrides cfg, vt52term.inc, раскрытие dskdef, comheader)
        ("bios_da00", "bios", {}, True, True, False),
        ("bios_db00", "bios", {"BIOS_ADDR": "0DB00H"}, True, True, False),
        ("monterm", "monterm", {}, False, False, False),
        ("vt52term_f500", "vt52term", {}, False, False, False),
        ("vt52term_f600", "vt52term", {"TERM_ADDR": "0F600H"}, False, False, False),
        ("comheader", "comheader", {}, False, False, True),
    ]
    expectations = {
        "bios_da00": ("bios.bin", "hello"),
        "bios_db00": ("biosDB00.bin", "hello"),
        "monterm": ("monterm.bin", "exact"),
        "vt52term_f500": ("vt52term.bin", "exact"),
        "vt52term_f600": ("vt52termf600.bin", "exact"),
        "comheader": (None, "struct"),
    }

    results = {}
    for name, srckey, cfg_ovr, needs_vt52, needs_disk, is_com in variants:
        print(f"\n--- {name} ---")
        try:
            cfg_text = transform_cfg(cfg_default, cfg_ovr)
            equs = parse_cfg_equs(cfg_text)
            src = sources[srckey]
            if needs_disk:
                src = transform_bios(src)
            if is_com:
                src = transform_comheader(src, com_payload)
            src = transform_if_conditions(src, equs)
            # DS-заполнение 0xFF как у asw (shipped-бинарники): #target rom в 8080-ci
            src = "#target rom\n" + src
            d = os.path.join(workdir, name)
            os.makedirs(d, exist_ok=True)
            fn = "comheader.asm" if is_com else (srckey + ".asm")
            with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
                f.write(src)
            incs = {"cfg.inc": cfg_text, "syscalls.inc": syscalls}
            if needs_vt52:
                incs["vt52term.inc"] = vt52inc
            for inc_name, inc_text in incs.items():
                with open(os.path.join(d, inc_name), "w", encoding="utf-8") as f:
                    f.write(inc_text)
            res = assemble(src, filename=os.path.join(d, fn), cpu_type="i8080")
        except Exception as e:
            print(f"  [FAIL] трансформация/сборка: {e}")
            failures += 1
            continue
        results[name] = res
        print(f"  success={res.success} origin=0x{res.origin:04X} size={len(res.binary)} "
              f"errors={len(res.errors)} warnings={len(res.warnings)}")
        for e in res.errors[:8]:
            print("  ERR:", e)
        for w in res.warnings[:4]:
            print("  WARN:", w)
        if not res.success:
            failures += 1
            continue
        binp = os.path.join(workdir, name + ".bin")
        with open(binp, "wb") as f:
            f.write(bytes(res.binary))
        expbin, mode = expectations[name]
        if expbin:
            old = open(os.path.join(REPO_BIN, expbin), "rb").read()
            new = bytes(res.binary)
            if old == new:
                # Побайтовое совпадение — всегда успех (независимо от режима);
                # после пересборки bin/ из исходников это ожидаемое состояние.
                print(f"  {expbin}: ПОБАЙТОВО ИДЕНТИЧНО ({len(old)} байт)")
            elif mode == "hello":
                diffs = [(i, x, y) for i, (x, y) in enumerate(zip(old, new)) if x != y]
                ok_len = len(old) == len(new)
                ok_case = all(chr(x).isalpha() and chr(y).isalpha()
                              and chr(x).lower() == chr(y).lower() and chr(x) != chr(y)
                              for _, x, y in diffs)
                print(f"  {expbin}: {len(diffs)} различий (ожидался только регистр HELLO); "
                      f"длина={'OK' if ok_len else 'FAIL'}, регистр={'OK' if ok_case else 'FAIL'}")
                if not (ok_len and ok_case and diffs):
                    failures += 1
            else:
                print(f"  [FAIL] {expbin}: побайтовые различия при режиме {mode}")
                failures += 1
        else:
            checks = {
                "origin == 0x0100": res.origin == 0x0100,
                "COMFILESTART == 0x0100": res.symbols.get("COMFILESTART") == 0x0100,
                "binary == payload": bytes(res.binary) == com_payload,
            }
            for k, v in checks.items():
                print(f"  [{'OK' if v else 'FAIL'}] {k}")
                if not v:
                    failures += 1

    # ключевые символы bios (M80FIX=2: CONIN/CONST не используются — консоль через VT52_*)
    if "bios_da00" in results:
        syms = {k.upper() for k in results["bios_da00"].symbols}
        need = ["BOOT", "WBOOT", "HOME", "SELDSK", "SETTRK", "SETSEC", "SETDMA",
                "READ", "WRITE", "GOCPM", "BOOT1", "COMAD", "LDB59", "EXLOOP", "OLDSP",
                "HELLO", "DPBASE", "DPE_0", "DPB_0", "XLT_0", "DIRBUF", "ALV_0", "CSV_0"]
        missing = [s for s in need if s not in syms]
        print(f"\n--- символы bios_da00: {len(syms)} всего, отсутствуют: {missing or '—'} ---")
        if missing:
            failures += 1

    # --- опциональная перекрёстная сборка asw ---
    if do_asw:
        from cpm_paths import optional_dir
        _d = optional_dir(ROOT, "ASW_TOOLS", "micro-80-cpm-git/tools", "../micro-80-cpm-git/tools")
        asw_tools = str(_d) if _d else ""
        asw = os.path.join(asw_tools, "asw.exe")
        p2bin = os.path.join(asw_tools, "p2bin.exe")
        if os.path.exists(asw) and os.path.exists(p2bin):
            print("\n--- перекрёстная сборка asw+p2bin ---")
            import subprocess
            awd = os.path.join(workdir, "asw")
            os.makedirs(awd, exist_ok=True)
            for fn in ("bios.asm", "monterm.asm", "vt52term.asm", "comheader.asm",
                       "cfg.inc", "syscalls.inc", "vt52term.inc", "dskdef.mac"):
                if fn.endswith(".asm"):
                    src_p = os.path.join(REPO_SRC, fn[:-4], fn)
                else:
                    src_p = os.path.join(REPO_INC, fn)
                shutil.copyfile(src_p, os.path.join(awd, fn))
            if com_payload:
                with open(os.path.join(awd, "bin.bin"), "wb") as f:
                    f.write(com_payload)
            jobs = [
                ("bios_da00", ["bios.asm"], "bios.p"),
                ("bios_db00", ["-D", "BIOS_ADDR=0DB00H", "bios.asm"], "biosdb00.p"),
                ("monterm", ["monterm.asm"], "monterm.p"),
                ("vt52term_f500", ["vt52term.asm"], "vt52.p"),
                ("vt52term_f600", ["-D", "TERM_ADDR=0F600H", "vt52term.asm"], "vt52f600.p"),
                ("comheader", ["comheader.asm"], "com.p"),
            ]
            for name, args, pfile in jobs:
                r = subprocess.run([asw, "-q", "-i", "."] + args + ["-o", pfile],
                                   cwd=awd, capture_output=True, text=True)
                if r.returncode != 0:
                    print(f"  [FAIL] {name}: asw rc={r.returncode} {r.stdout.strip()} {r.stderr.strip()}")
                    failures += 1
                    continue
                r2 = subprocess.run([p2bin, pfile, name + "_asw.bin"], cwd=awd, capture_output=True, text=True)
                if r2.returncode != 0:
                    print(f"  [FAIL] {name}: p2bin rc={r2.returncode}")
                    failures += 1
                    continue
                aw = open(os.path.join(awd, name + "_asw.bin"), "rb").read()
                ci = results.get(name)
                if ci is not None and bytes(ci.binary) == aw:
                    print(f"  {name}: asw == 8080-ci ИДЕНТИЧНО ({len(aw)} байт)")
                elif ci is not None:
                    print(f"  [FAIL] {name}: asw != 8080-ci (asw={len(aw)}, ci={len(ci.binary)})")
                    failures += 1
                else:
                    print(f"  {name}: asw собран ({len(aw)} байт), сравнение пропущено")
        else:
            print(f"\n--- asw не найден в {asw_tools} — перекрёстная проверка пропущена ---")
    return results, failures

# ================= 3. Спот-проверки остального набора =================

def suite_checks(workdir, results):
    global failures
    print("\n=== дизассемблер: реальные артефакты ===")
    dis = I8080Disassembler(cpu_type="i8080")

    def mem_dict(data, base):
        return {base + i: b for i, b in enumerate(data)}

    mono = bytes(results["monterm"].binary)
    lines = dis.disassemble(mem_dict(mono, 0xF500), 0xF500, len(mono))
    targets = {t for _, _, _, _, t in lines if t is not None}
    check("monterm: 4 JMP на точки входа монитора",
          len(lines) == 4 and targets == {0xF809, 0xF803, 0xF812, 0xF818},
          f"цели={sorted(hex(t) for t in targets)}")

    vt = bytes(results["vt52term_f500"].binary)
    lines = dis.disassemble(mem_dict(vt, 0xF500), 0xF500, len(vt))
    text = " ".join(asm for _, _, asm, _, _ in lines).upper()
    check("vt52term: дизассемблирован без ошибок, MVI M/DAD/CPI присутствуют",
          len(lines) > 50 and "MVI M" in text and "DAD" in text and "CPI" in text,
          f"строк={len(lines)}")

    bio = bytes(results["bios_da00"].binary)
    lines = dis.disassemble(mem_dict(bio, 0xDA00), 0xDA00, len(bio))
    text = " ".join(asm for _, _, asm, _, _ in lines).upper()
    check("bios: дизассемблирован без ошибок, таблица переходов/DAD/XCHG/DI",
          len(lines) > 100 and "JMP" in text and "DAD" in text and "XCHG" in text
          and any(mn.strip().upper() == "DI" for _, _, mn, _, _ in lines),
          f"строк={len(lines)}")

    print("\n=== эмулятор + трассировка: синтетическая программа ===")
    PROG = """\
; Синтетическая программа — проверка преобразованных мнемоник в эмуляторе 8080-ci
        ORG     0100H
START:  DI              ; DI — запрет прерываний (флаги арифметики не меняет)
        EI              ; EI — разрешение прерываний
        MVI     A,00H
        MVI     B,05H
LOOP:   INR     A       ; A++
        DCR     B       ; B--
        JNZ     LOOP    ; 5 итераций
        CPI     05H     ; A=5 -> Z=1
        JNZ     FAIL    ; не выполняется (доказательство CPI+JNZ)
        LXI     H,2000H
        LXI     B,0040H
        DAD     B       ; HL=2000+0040=2040
        XCHG            ; DE=2040, HL=0000
        LXI     H,2060H
        MVI     M,0A5H  ; MVI M,nn — (2060)=A5
        INX     H
        MOV     M,A     ; MOV M,r — (2061)=05
        PUSH    PSW     ; сохранить A+флаги
        MVI     A,0FFH
        POP     PSW     ; восстановить A=05
        XRA     A       ; A=00 — чистое конечное состояние
        HLT             ; останов
FAIL:   HLT             ; недостижимо
        END
"""
    res = assemble(PROG, filename="suite_prog.asm", cpu_type="i8080")
    check("синтетическая программа собрана", res.success, f"size={len(res.binary)}")
    if res.success:
        try:
            from i8080_ci.headless_host import HeadlessHost
            host = HeadlessHost()
            host.load_binary(bytes(res.binary), 0x0100)
            emu, dis2, mem = host.emulator, host.disassembler, host.mem_data
        except Exception:
            from i8080_emulator import I8080Emulator
            mem = {0x0100 + i: b for i, b in enumerate(res.binary)}
            emu = I8080Emulator(mem)
            emu.set_pc(0x0100)
            dis2 = I8080Disassembler(cpu_type="i8080")
        trace, steps = [], 0
        while not getattr(emu, "halted", False) and steps < 100:
            pc = emu.pc
            op = mem.get(pc, 0)
            l1 = dis2.disassemble({pc: op}, pc, 1)
            trace.append((pc, op, l1[0][2] if l1 else "?"))
            emu.step()
            steps += 1
        A = emu.get_reg("A"); DE = emu.get_reg_pair("DE"); HL = emu.get_reg_pair("HL")
        check("эмулятор: halted + конечное состояние (A=00, DE=2040, HL=2061, "
              "(2060)=A5, (2061)=05)",
              bool(getattr(emu, "halted", False)) and A == 0x00 and DE == 0x2040
              and HL == 0x2061 and mem.get(0x2060) == 0xA5 and mem.get(0x2061) == 0x05,
              f"шагов={steps}, A={A:02X}, DE={DE:04X}, HL={HL:04X}")
        ttext = " ".join(mn for _, _, mn in trace).upper()
        need_mn = ["DI", "EI", "MVI", "INR", "DCR", "JNZ", "CPI", "DAD", "XCHG",
                   "PUSH", "POP", "XRA", "HLT"]
        absent = [m for m in need_mn if m not in ttext]
        check("трассировка: все мнемоники группы присутствуют", not absent,
              f"отсутствуют: {absent or '—'}")

    print("\n=== линковщик: двухмодульная CP/M-style сборка ===")
    TERM_MOD = """\
; Модуль терминала (стиль monterm/vt52term) — проверка линковщика 8080-ci
        CPU     8080
        ORG     0F500H
        EXPORT  VT52_CO
        EXPORT  VT52_CI
VT52_CO:
        MVI     A,0C1H
        RET
VT52_CI:
        MVI     A,0C2H
        RET
        END
"""
    BIOS_MOD = """\
; BIOS-модуль (стиль bios.asm) — проверка линковщика 8080-ci
        CPU     8080
        ORG     0DA00H
        IMPORT  VT52_CO
        IMPORT  VT52_CI
        JMP     VT52_CO
        JMP     VT52_CI
END_ENTRY:
        HLT
        END
"""
    r_term = assemble(TERM_MOD, filename="term_mod.asm", cpu_type="i8080")
    r_bios = assemble(BIOS_MOD, filename="bios_mod.asm", cpu_type="i8080")
    check("модули собраны (term/bios)", r_term.success and r_bios.success)
    if r_term.success and r_bios.success:
        obj_t = obj_from_asm_result(r_term, source_name="term_mod.asm")
        obj_b = obj_from_asm_result(r_bios, source_name="bios_mod.asm")
        save_obj(os.path.join(workdir, "term_mod.obj"), obj_t)
        save_obj(os.path.join(workdir, "bios_mod.obj"), obj_b)
        lnk = os.path.join(workdir, "link_test.lnk")
        with open(lnk, "w", encoding="utf-8") as f:
            f.write("INPUT bios_mod.obj term_mod.obj\nOUTPUT link_test.bin\n"
                    "MAP link_test.map\nORIGIN 0xDA00\nSIZE 0x10000\nFILL 0\n")
        lr = link_from_script(lnk)
        check("линковка успешна", lr.success, f"symbols={len(lr.symbols)}")
        if lr.success:
            img, base = lr.binary, lr.origin
            co, ci = lr.symbols.get("VT52_CO"), lr.symbols.get("VT52_CI")
            check("переадресации JMP разрешены (JMP->VT52_CO/VT52_CI)",
                  co is not None and ci is not None
                  and img[base] == 0xC3 and img[base + 1] == co & 0xFF and img[base + 2] == (co >> 8) & 0xFF
                  and img[base + 3] == 0xC3 and img[base + 4] == ci & 0xFF and img[base + 5] == (ci >> 8) & 0xFF,
                  f"VT52_CO={co and hex(co)}, VT52_CI={ci and hex(ci)}")
            ee = lr.symbols.get("END_ENTRY")
            check("последовательная компоновка (term_mod за END_ENTRY)",
                  ee is not None and img[ee + 1:ee + 7] == bytes([0x3E, 0xC1, 0xC9, 0x3E, 0xC2, 0xC9]))
            check("map_text сгенерирован", bool(lr.map_text))
            print("  [наблюдение] output_size=max(size, origin+max(org+size)) — при origin≠0")
            print("  образ раздут fill-ом (особенность линковщика, не ошибка сборки)")

# ================= main =================

def main():
    do_asw = "--asw" in sys.argv
    workdir = tempfile.mkdtemp(prefix="intel_conv_")
    print(f"Рабочий каталог: {workdir}")
    try:
        print("=== 1-2. Сборка 6 вариантов (assemble8080) + сравнение с bin ===")
        results, _ = build_and_compare(workdir, do_asw)
        if results:
            suite_checks(workdir, results)
    finally:
        pass  # рабочий каталог сохранён для inspection артефактов
    print(f"\nИТОГ: {'PASS' if failures == 0 else f'FAIL ({failures})'}")
    return 0 if failures == 0 else 1

if __name__ == "__main__":
    sys.exit(main())