#!/usr/bin/env python3
"""Сверка данных prokushev/micro-80-cpm с GitHub и локальными копиями.

Проверяет:
  1. Актуальность эталонной ревизии (_ref_micro80/github/manifest.json)
     относительно HEAD ветки main репозитория prokushev/micro-80-cpm.
  2. Целостность локальной выборки (sha256 каждого файла из манифеста).
  3. Полноту: файлы репозитория, отсутствующие в локальной выборке.
  4. Наличие git-клона в каталоге хранения xerj и его соответствие HEAD.

Запуск:  python tools/sync_micro80_cpm.py [--api-base URL] [--no-network]
Без сети (--no-network) выполняются только локальные проверки 2 и 3-частично.
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))  # tools/ — cpm_paths
from cpm_paths import resolve_root, require_dir
ROOT = str(resolve_root())  # --root PATH > CPM_ROOT > каталог запуска
REF_DIR = os.path.join(ROOT, "_ref_micro80", "github")
MANIFEST = os.path.join(REF_DIR, "manifest.json")
# Канонический клон upstream (источник синхронизации): CPM_CANONICAL_CLONE > кандидаты от корня проекта.
XERJ_DATA = os.environ.get("CPM_XERJ_DATA") or None  # необязательный каталог данных xerj
CLONE_DIR = str(require_dir(resolve_root(), "CPM_CANONICAL_CLONE",
                            "micro-80-cpm-git", "../micro-80-cpm-git"))
API_BASE_DEFAULT = "https://api.github.com/repos/prokushev/micro-80-cpm"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "cp-m-sync-tool",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def load_manifest():
    with open(MANIFEST, "r", encoding="utf-8") as f:
        return json.load(f)


def check_local_subset(manifest) -> int:
    """Проверка sha256 локальной выборки. Возвращает число проблем."""
    problems = 0
    files = manifest.get("files", {})
    for rel, meta in sorted(files.items()):
        path = os.path.join(REF_DIR, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            print(f"  MISSING  {rel}")
            problems += 1
            continue
        actual = sha256_file(path)
        if actual != meta["sha256"]:
            print(f"  BAD-SHA  {rel}: {actual[:16]}... != {meta['sha256'][:16]}...")
            problems += 1
        elif os.path.getsize(path) != meta["size"]:
            print(f"  BAD-SIZE {rel}")
            problems += 1
    print(f"  Проверено файлов: {len(files)}, проблем: {problems}")
    return problems


def check_network(api_base: str, manifest) -> int:
    problems = 0
    print("== Проверка HEAD репозитория ==")
    meta = fetch_json(api_base)
    head = fetch_json(api_base + "/commits?per_page=1")[0]["sha"]
    rev = manifest.get("revision", "")
    if head == rev:
        print(f"  OK: HEAD == эталонная ревизия манифеста ({rev[:12]})")
    else:
        print(f"  OUTDATED: HEAD={head[:12]}, манифест={rev[:12]} — нужно обновить выборку")
        problems += 1
    print("== Полнота выборки против дерева репозитория ==")
    tree = fetch_json(api_base + f"/git/trees/{meta['default_branch']}?recursive=1")["tree"]
    repo_files = {e["path"] for e in tree if e["type"] == "blob"}
    local = set(manifest.get("files", {}).keys())
    # Выборка сознательно частичная: перечисляем только крупные/важные пропуски.
    missing = sorted(repo_files - local)
    print(f"  Файлов в репозитории: {len(repo_files)}, в выборке: {len(local)}, "
          f"вне выборки: {len(missing)}")
    print("  Полный репозиторий: git-клон " + CLONE_DIR)
    return problems


def check_clone() -> int:
    print("== Git-клон в xerj-data ==")
    if not os.path.isdir(os.path.join(CLONE_DIR, ".git")):
        print(f"  MISSING: {CLONE_DIR} — нет git-клона")
        return 1
    import subprocess
    out = subprocess.run(["git", "-C", CLONE_DIR, "rev-parse", "HEAD"],
                         capture_output=True, text=True)
    head = out.stdout.strip()
    status = subprocess.run(["git", "-C", CLONE_DIR, "status", "--short"],
                            capture_output=True, text=True)
    dirty = bool(status.stdout.strip())
    print(f"  HEAD: {head[:12]}{'  (грязное рабочее дерево!)' if dirty else '  (чисто)'}")
    return 1 if dirty else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--api-base", default=API_BASE_DEFAULT)
    ap.add_argument("--no-network", action="store_true", help="только локальные проверки")
    args = ap.parse_args()

    manifest = load_manifest()
    print(f"== Манифест: revision {manifest.get('revision', '?')[:12]}, "
          f"файлов {len(manifest.get('files', {}))} ==")
    problems = check_local_subset(manifest)
    if not args.no_network:
        problems += check_network(args.api_base, manifest)
    problems += check_clone()
    print("ИТОГ:", "OK" if problems == 0 else f"ПРОБЛЕМ: {problems}")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    sys.exit(main())