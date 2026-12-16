# -*- coding: utf-8 -*-
"""Пересборка бинарных артефактов _ref_micro80/github/bin из конвертированных
исходников Intel 8080 (мнемоники Intel, строго по OPCODE_REFERENCE.md).

После того как конвертация Z80->Intel 8080 дала побайтовое совпадение с
поставочными бинами, пересобираем все бинарники, которые строятся из четырёх
преобразованных исходников (bios.asm, monterm.asm, vt52term.asm; comheader.asm —
шаблон COM-заголовка, без именованного бина), чтобы bin/ точно соответствовал
новым исходникам (в т.ч. HELLO верхним регистром).

Конвейер сборки тот же, что в verify_intel_conversion.py (преобразования под
особенности 8080-ci: IFNDEF->EQU, раскрытие dskdef-макросов, литеральные условия
IF, hex с ведущим нулём, #target rom для DS-заполнения 0xFF). Дополнительно —
перекрёстная проверка тулчейном asw+p2bin канонического клона (путь через
ASW_TOOLS или кандидаты относительно корня проекта (micro-80-cpm/tools); если инструмент
не найден — перекрёстная проверка пропускается.

Запуск:  python tools\\rebuild_bins_from_intel.py
Код возврата: 0 = все бинарники пересобраны, 1 = есть ошибка.
"""
import sys, os, hashlib, shutil, subprocess, tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# Переиспользуем преобразования и пути репозитория из verify_intel_conversion.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # tools/
import verify_intel_conversion as v                              # noqa: E402
from assemble8080 import assemble                                # noqa: E402

# (имя варианта, ключ исходника, overrides cfg, нужен vt52term.inc, раскрыть dskdef, целевой bin)
# Зеркалит варианты verify_intel_conversion.py (без comheader — у него нет именованного бина).
VARIANTS = [
    ("bios_da00",     "bios",     {},                     True,  True,  "bios.bin"),
    ("bios_db00",     "bios",     {"BIOS_ADDR": "0DB00H"}, True,  True,  "biosDB00.bin"),
    ("monterm",       "monterm",  {},                     False, False, "monterm.bin"),
    ("vt52term_f500", "vt52term", {},                     False, False, "vt52term.bin"),
    ("vt52term_f600", "vt52term", {"TERM_ADDR": "0F600H"}, False, False, "vt52termf600.bin"),
]

def sha256(b):
    return hashlib.sha256(b).hexdigest()

def build_one(name, srckey, cfg_ovr, needs_vt52, needs_disk, sources, cfg_default, syscalls, vt52inc, workdir):
    """Трансформация + сборка одного варианта через assemble8080 (конвейер verify)."""
    cfg_text = v.transform_cfg(cfg_default, cfg_ovr)
    equs = v.parse_cfg_equs(cfg_text)
    src = sources[srckey]
    if needs_disk:
        src = v.transform_bios(src)
    src = v.transform_if_conditions(src, equs)
    # DS-заполнение 0xFF как у asw (поставочные бинарники): #target rom в 8080-ci.
    src = "#target rom\n" + src
    d = os.path.join(workdir, name)
    os.makedirs(d, exist_ok=True)
    fn = srckey + ".asm"
    with open(os.path.join(d, fn), "w", encoding="utf-8") as f:
        f.write(src)
    incs = {"cfg.inc": cfg_text, "syscalls.inc": syscalls}
    if needs_vt52:
        incs["vt52term.inc"] = vt52inc
    for iname, itext in incs.items():
        with open(os.path.join(d, iname), "w", encoding="utf-8") as f:
            f.write(itext)
    return assemble(src, filename=os.path.join(d, fn), cpu_type="i8080")

def asw_crosscheck(workdir, results, sources, do_asw):
    """Перекрёстная сборка asw+p2bin; возвращает True при полном совпадении."""
    if not do_asw:
        return None
    from cpm_paths import optional_dir  # tools/ в sys.path (см. импорты вверху файла)
    _d = optional_dir(v.ROOT, "ASW_TOOLS", "micro-80-cpm-git/tools", "../micro-80-cpm-git/tools")
    asw_tools = str(_d) if _d else ""
    asw = os.path.join(asw_tools, "asw.exe")
    p2bin = os.path.join(asw_tools, "p2bin.exe")
    if not (os.path.exists(asw) and os.path.exists(p2bin)):
        print("\n--- кросс-ассемблер не найден (ASW_TOOLS не задан/не найден) — перекрёстная проверка пропущена ---")
        return None
    print("\n--- перекрёстная сборка asw+p2bin ---")
    awd = os.path.join(workdir, "asw")
    os.makedirs(awd, exist_ok=True)
    for fn in ("bios.asm", "monterm.asm", "vt52term.asm",
               "cfg.inc", "syscalls.inc", "vt52term.inc", "dskdef.mac"):
        src_p = os.path.join(v.REPO_SRC, fn[:-4], fn) if fn.endswith(".asm") else os.path.join(v.REPO_INC, fn)
        shutil.copyfile(src_p, os.path.join(awd, fn))
    # (имя варианта, аргументы asw, .p-файл, целевой bin) — без comheader.
    jobs = [
        ("bios_da00",     ["bios.asm"],                                 "bios.p"),
        ("bios_db00",     ["-D", "BIOS_ADDR=0DB00H", "bios.asm"],       "biosdb00.p"),
        ("monterm",       ["monterm.asm"],                               "monterm.p"),
        ("vt52term_f500", ["vt52term.asm"],                              "vt52.p"),
        ("vt52term_f600", ["-D", "TERM_ADDR=0F600H", "vt52term.asm"],    "vt52f600.p"),
    ]
    ok = True
    for name, args, pfile in jobs:
        r = subprocess.run([asw, "-q", "-i", "."] + args + ["-o", pfile],
                           cwd=awd, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"  [FAIL] {name}: asw rc={r.returncode} {(r.stdout or '').strip()} {(r.stderr or '').strip()}")
            ok = False
            continue
        r2 = subprocess.run([p2bin, pfile, name + "_asw.bin"], cwd=awd, capture_output=True, text=True)
        if r2.returncode != 0:
            print(f"  [FAIL] {name}: p2bin rc={r2.returncode}")
            ok = False
            continue
        aw = open(os.path.join(awd, name + "_asw.bin"), "rb").read()
        ci = results.get(name)
        if ci is not None and bytes(ci.binary) == aw:
            print(f"  {name}: asw == 8080-ci ИДЕНТИЧНО ({len(aw)} байт)")
        elif ci is not None:
            print(f"  [FAIL] {name}: asw != 8080-ci (asw={len(aw)}, ci={len(ci.binary)})")
            ok = False
    return ok

def main():
    cfg_default = v.read(os.path.join(v.REPO_INC, "cfg.inc"))
    syscalls = v.read(os.path.join(v.REPO_INC, "syscalls.inc"))
    vt52inc = v.read(os.path.join(v.REPO_INC, "vt52term.inc"))
    sources = {
        "bios": v.read(os.path.join(v.REPO_SRC, "bios", "bios.asm")),
        "monterm": v.read(os.path.join(v.REPO_SRC, "monterm", "monterm.asm")),
        "vt52term": v.read(os.path.join(v.REPO_SRC, "vt52term", "vt52term.asm")),
    }
    do_asw = "--asw" in sys.argv[1:] or os.environ.get("REBUILD_ASW", "1") == "1"
    workdir = tempfile.mkdtemp(prefix="rebuild_intel_")
    results = {}
    failures = 0
    print("=== пересборка bin/ из конвертированных исходников Intel 8080 ===\n")
    for name, srckey, cfg_ovr, needs_vt52, needs_disk, target in VARIANTS:
        try:
            res = build_one(name, srckey, cfg_ovr, needs_vt52, needs_disk,
                            sources, cfg_default, syscalls, vt52inc, workdir)
        except Exception as e:
            print(f"[FAIL] {name} -> {target}: трансформация/сборка: {e}")
            failures += 1
            continue
        results[name] = res
        if not res.success:
            print(f"[FAIL] {name} -> {target}: ошибки ассемблера: {res.errors[:5]}")
            failures += 1
            continue
        new = bytes(res.binary)
        binp = os.path.join(v.REPO_BIN, target)
        old = open(binp, "rb").read() if os.path.exists(binp) else b""
        with open(binp, "wb") as f:
            f.write(new)
        tag = "ИЗМЕНЁН" if old != new else "идентичен"
        print(f"[OK]   {target:16} {len(old):5} -> {len(new):5} байт  origin=0x{res.origin:04X}  "
              f"sha {sha256(old)[:12] or '—':12} -> {sha256(new)[:12]}  ({tag})")
        if not res.errors and not res.warnings:
            pass
        elif res.warnings:
            print(f"        предупреждения: {len(res.warnings)}")
    asw_ok = asw_crosscheck(workdir, results, sources, do_asw)
    if asw_ok is False:
        failures += 1
    shutil.rmtree(workdir, ignore_errors=True)
    print(f"\n=== ИТОГ пересборки: {'PASS' if failures == 0 else 'FAIL'} "
          f"({len(VARIANTS) - (1 if failures else 0)}/{len(VARIANTS)} бинарников) ===")
    return 0 if failures == 0 else 1

if __name__ == "__main__":
    sys.exit(main())