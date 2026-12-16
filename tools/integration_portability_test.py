# -*- coding: utf-8 -*-
"""integration_portability_test.py — проверка переносимости путей инструментов.

Проверяет контракт tools/cpm_paths.py и отсутствие зашитых абсолютных путей:
  1. resolve_root по каталогу запуска (cwd);
  2. resolve_root по явному аргументу --root PATH;
  3. resolve_root по переменной окружения CPM_ROOT;
  4. валидация: некорректный корень → понятная ошибка (ненулевой код);
  5. статический скан tools/*.py: нет зашитых 'C:\\AI\\CP_M', 'C:\\xerj-data',
     'C:\\Мега-80'; внешние входы параметризованы (CPM_CANONICAL_CLONE,
     CPM_THIRD_PARTY, ASW_TOOLS).

Запуск (рабочий каталог: --root PATH > CPM_ROOT > каталог запуска):
    python tools\\integration_portability_test.py
Код возврата: 0 = все проверки пройдены, 1 = есть FAIL.
Отчёт: artifacts/coordinator/CPM_INTEGRATION_PORTABILITY/portability_report.json.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from cpm_paths import resolve_root  # noqa: E402

ROOT = resolve_root()
OUT = ROOT / "artifacts" / "coordinator" / "CPM_INTEGRATION_PORTABILITY"
OUT.mkdir(parents=True, exist_ok=True)

results = []


def chk(name, ok, detail=""):
    results.append({"check": name, "pass": bool(ok), "detail": str(detail)})
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


# Проба для субпроцессов: печатает разрешённый корень.
PROBE = '''import sys
from pathlib import Path
sys.path.insert(0, {tools!r})
from cpm_paths import resolve_root
print(resolve_root(sys.argv[1:]))
'''.format(tools=str(TOOLS))

tmp = Path(tempfile.mkdtemp(prefix="cpm_portability_"))
probe = tmp / "probe.py"
probe.write_text(PROBE, encoding="utf-8")
py = sys.executable


def run_probe(cwd, args=None, env_extra=None):
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")  # предсказуемая кодировка вывода пробы
    if env_extra:
        env.update(env_extra)
    return subprocess.run([py, str(probe)] + (args or []), cwd=str(cwd), env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


# ============ 1-3. Три режима задания рабочего каталога ============
print("=== Режимы resolve_root ===")
r = run_probe(ROOT)  # каталог запуска = проект
chk("cwd-режим: запуск из каталога проекта", r.returncode == 0 and r.stdout.strip() == str(ROOT),
    r.stdout.strip() or r.stderr.strip()[:120])

r = run_probe(tmp, ["--root", str(ROOT)])  # явный аргумент из чужого cwd
chk("--root-режим: явный аргумент из чужого каталога",
    r.returncode == 0 and r.stdout.strip() == str(ROOT),
    r.stdout.strip() or r.stderr.strip()[:120])

r = run_probe(tmp, env_extra={"CPM_ROOT": str(ROOT)})  # переменная окружения
chk("CPM_ROOT-режим: переменная окружения из чужого каталога",
    r.returncode == 0 and r.stdout.strip() == str(ROOT),
    r.stdout.strip() or r.stderr.strip()[:120])

# ============ 4. Валидация некорректного корня ============
print("=== Валидация ===")
r = run_probe(tmp, ["--root", str(tmp)])  # temp-каталог не содержит структуру проекта
chk("некорректный корень: ненулевой код + пояснение",
    r.returncode != 0 and "не является корнем" in (r.stderr + r.stdout),
    (r.stderr or r.stdout).strip()[:120])

# ============ 5. Статический скан зашитых путей ============
print("=== Статический скан tools/*.py ===")
hard = ["C:\\AI\\CP_M", "C:/AI/CP_M", "C:\\xerj-data", "C:/xerj-data",
        "C:\\Мега-80", "C:/Мега-80"]
must_have = {
    "CPM_CANONICAL_CLONE": ["apply_cpm_update.py", "sync_micro80_cpm.py", "update_ref_manifest.py"],
    "CPM_THIRD_PARTY": ["verify_third_party_image.py", "verify_third_party_unknown_cmd_fix.py"],
    "ASW_TOOLS": ["rebuild_bins_from_intel.py", "verify_intel_conversion.py"],
}
bad_files = []
missing_params = []
for p in sorted(TOOLS.glob("*.py")):
    if p.name == "integration_portability_test.py":
        continue  # сам тест содержит образцы искомых литералов
    src = p.read_text(encoding="utf-8", errors="replace")
    flat = src.replace("\\\\", "\\")
    for h in hard:
        if h in flat:
            bad_files.append(f"{p.name}: {h}")
for env_name, files in must_have.items():
    for fn in files:
        src = (TOOLS / fn).read_text(encoding="utf-8", errors="replace")
        if env_name not in src:
            missing_params.append(f"{fn}: нет {env_name}")
chk("нет зашитых абсолютных путей в tools/*.py", not bad_files, "; ".join(bad_files) or "чисто")
chk("внешние входы параметризованы (env-переменные)", not missing_params,
    "; ".join(missing_params) or "все на месте")

# ============ Отчёт ============
passed = sum(1 for r_ in results if r_["pass"])
report = {
    "test": "integration_portability_test",
    "root": str(ROOT),
    "modes": ["cwd (каталог запуска)", "--root PATH", "CPM_ROOT env"],
    "passed": passed,
    "total": len(results),
    "ok": passed == len(results),
    "checks": results,
}
(OUT / "portability_report.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\nИТОГ: {passed}/{len(results)} PASS — отчёт: {OUT/'portability_report.json'}")
sys.exit(0 if passed == len(results) else 1)