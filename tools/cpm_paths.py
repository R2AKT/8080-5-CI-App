# -*- coding: utf-8 -*-
"""cpm_paths.py — переносимость путей инструментов проекта CP_M.

Правила определения корня проекта (по убыванию приоритета):
  1. явный аргумент командной строки: --root PATH или --root=PATH;
  2. переменная окружения CPM_ROOT;
  3. текущий рабочий каталог (каталог запуска инструмента).

Каталог считается корнем проекта CP_M, если в нём присутствуют подкаталоги
_ref_micro80/github, profiles, images, tools. Иначе инструмент останавливается
с пояснением и подсказкой, как задать рабочий каталог.

Необязательные внешние каталоги (канонический клон upstream-репозитория,
область стороннего анализа, каталог xerj-данных, кросс-ассемблер) задаются
переменными окружения CPM_CANONICAL_CLONE, CPM_THIRD_PARTY, CPM_XERJ_DATA,
ASW_TOOLS; если они не заданы, инструмент ищет их в раскладках относительно
корня проекта, а при отсутствии корректно пропускает соответствующую проверку
с предупреждением (или останавливается с пояснением — для обязательных входов).

Примеры запуска:
    python tools\\build_boot_image.py                      # из каталога проекта
    python tools\\build_boot_image.py --root D:\\cpm       # явный рабочий каталог
    set CPM_ROOT=D:\\cpm && python tools\\build_boot_image.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Обязательные составляющие корня проекта CP_M.
REQUIRED_PARTS = (
    ("_ref_micro80", "github"),
    ("profiles",),
    ("images",),
    ("tools",),
)


def resolve_root(argv=None, default=None) -> Path:
    """Корень проекта: --root/--root= > CPM_ROOT > default > текущий каталог.

    Аргументы командной строки читаются только в форме --root PATH / --root=PATH
    (позиционные аргументы инструментов остаются для их собственных целей).
    При отсутствии валидного корня — SystemExit с пояснением.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    root = None
    for i, a in enumerate(args):
        if a == "--root" and i + 1 < len(args):
            root = args[i + 1]
            break
        if a.startswith("--root="):
            root = a.split("=", 1)[1]
            break
    if root is None:
        root = os.environ.get("CPM_ROOT")
    if root is None:
        root = default if default is not None else os.getcwd()
    p = Path(root).resolve()
    missing = ["/".join(part) for part in REQUIRED_PARTS
               if not (p.joinpath(*part)).is_dir()]
    if missing:
        raise SystemExit(
            f"Ошибка: '{p}' не является корнем проекта CP_M "
            f"(отсутствуют: {', '.join(missing)}).\n"
            "Задайте рабочий каталог: --root PATH или переменная окружения "
            "CPM_ROOT, либо запустите из каталога проекта."
        )
    return p


def optional_dir(root: Path, env_name: str, *rel_candidates: str):
    """Необязательный внешний каталог: переменная окружения > кандидаты от корня.

    Переменная окружения приоритетна (возвращается как задана, даже если каталог
    не существует — ответственность на вызывающей стороне). Иначе первым
    возвращается первый существующий кандидат относительно корня проекта;
    если ничего не найдено — None (вызывающий корректно пропускает проверку).
    """
    v = os.environ.get(env_name)
    if v:
        return Path(v)
    for rel in rel_candidates:
        p = (Path(root) / rel).resolve()
        if p.is_dir():
            return p
    return None


def require_dir(root: Path, env_name: str, *rel_candidates: str) -> Path:
    """Обязательный внешний каталог: optional_dir или SystemExit с пояснением."""
    d = optional_dir(root, env_name, *rel_candidates)
    if d is None:
        cands = ", ".join(rel_candidates) if rel_candidates else "—"
        raise SystemExit(
            f"Ошибка: внешний каталог не найден ({env_name}). "
            f"Проверены: переменная {env_name}; кандидаты относительно корня: {cands}. "
            f"Задайте {env_name}=PATH на нужный каталог."
        )
    return d