# -*- coding: utf-8 -*-
"""
build_snapshot.py — регенерация среза проекта PROJECT_SNAPSHOT.md.

Обновляет:
  - шапку (дата генерации, статистика: код / тесты / профили);
  - блок «Срез <дата>» (описание последнего раунда изменений);
  - дерево проекта (Раздел 1) — текущее состояние каталога.

Описательные разделы (Раздел 2 «Описание модулей» и далее) сохраняются как есть.

Формат дерева: директории первыми (алфавит, case-insensitive), затем файлы;
отступ 4 пробела на уровень; префиксы ├──/└──/│; у файлов — '[N строк]'
(строки = splitlines() при чтении utf-8 с errors='replace').
Исключаются: .git, __pycache__, .pytest_cache, node_modules, .mypy_cache.

Использование:
    python build_snapshot.py [project_root] [output_file]

По умолчанию project_root — каталог скрипта, output_file — PROJECT_SNAPSHOT.md
в project_root.
"""
import io
import os
import sys
from datetime import datetime

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SKIP_DIRS = {'.git', '__pycache__', '.pytest_cache', 'node_modules', '.mypy_cache'}


def count_lines(path):
    """Число строк файла (utf-8, errors='replace'); 0 при ошибке чтения."""
    try:
        with io.open(path, 'r', encoding='utf-8', errors='replace') as f:
            return len(f.read().splitlines())
    except OSError:
        return 0


def tree_lines(dirpath, prefix=''):
    """Строки дерева каталога в формате среза (директории первыми)."""
    entries = []
    try:
        names = os.listdir(dirpath)
    except OSError:
        return []
    dirs = sorted([n for n in names if os.path.isdir(os.path.join(dirpath, n))
                   and n not in SKIP_DIRS], key=str.lower)
    files = sorted([n for n in names if os.path.isfile(os.path.join(dirpath, n))
                    and n not in SKIP_DIRS], key=str.lower)
    out = []
    items = [(d, True) for d in dirs] + [(f, False) for f in files]
    for i, (name, is_dir) in enumerate(items):
        last = (i == len(items) - 1)
        conn = '└── ' if last else '├── '
        p = os.path.join(dirpath, name)
        if is_dir:
            out.append(f'{prefix}{conn}{name}/')
            out.extend(tree_lines(p, prefix + ('    ' if last else '│   ')))
        else:
            out.append(f'{prefix}{conn}{name}  [{count_lines(p)} строк]')
    return out


def stats(root):
    """Статистика: (код_файлов, код_строк, тест_файлов, тест_строк, проф_файлов, проф_строк)."""
    code_files = code_lines = test_files = test_lines = 0
    prof_files = prof_lines = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel = os.path.relpath(dirpath, root)
        top = rel.split(os.sep)[0] if rel != '.' else '.'
        for fn in filenames:
            p = os.path.join(dirpath, fn)
            n = count_lines(p)
            if top == 'tests':
                test_files += 1
                test_lines += n
            elif top == 'profiles':
                prof_files += 1
                prof_lines += n
            elif fn.endswith('.py'):
                code_files += 1
                code_lines += n
    return code_files, code_lines, test_files, test_lines, prof_files, prof_lines


def build_note(cf, cl, tf, tl, pf, pl, extra=None):
    """Блок «Срез <дата>» для шапки. extra — список строк-пояснений раунда."""
    note = [
        f'> **Срез {datetime.now().strftime("%Y-%m-%d")} (build_snapshot.py):** ',
        f'> код: {cf} файлов / {cl} строк; тесты: {tf} файлов / {tl} строк; '
        f'профили: {pf} файлов / {pl} строк.',
    ]
    if extra:
        note.extend(extra)
    return note


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    root = os.path.abspath(argv[0]) if argv else os.path.dirname(os.path.abspath(__file__))
    out = argv[1] if len(argv) > 1 else os.path.join(root, 'PROJECT_SNAPSHOT.md')

    with io.open(out, 'r', encoding='utf-8', errors='replace') as f:
        src = f.read()
    nl = '\r\n' if '\r\n' in src else '\n'
    lines = src.split(nl)

    cf, cl, tf, tl, pf, pl = stats(root)
    now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    # --- шапка: дата и статистика ---
    for prefix, value in (
        ('> Сгенерировано:', f'> Сгенерировано: {now}'),
        ('> Код:', f'> Код: {cf} файлов, {cl} строк'),
        ('> Тесты:', f'> Тесты: {tf} файлов, {tl} строк'),
        ('> Профили:', f'> Профили: {pf} файлов, {pl} строк'),
    ):
        idx = [n for n, l in enumerate(lines) if l.startswith(prefix)]
        if idx:
            lines[idx[0]] = value

    # --- блок «Срез» : существующий ручной сохраняется, иначе вставить общий ---
    note_idx = [n for n, l in enumerate(lines)
                if l.startswith('> **Срез') or l.startswith('> **Обновление')]
    if not note_idx:
        i_prof = next(n for n, l in enumerate(lines) if l.startswith('> Профили:'))
        lines[i_prof + 1:i_prof + 1] = build_note(cf, cl, tf, tl, pf, pl)

    # --- дерево Раздела 1 ---
    try:
        i_head = next(n for n, l in enumerate(lines) if l.startswith('■ РАЗДЕЛ 1'))
        j = next(n for n in range(i_head, len(lines)) if lines[n].strip().startswith('```'))
        k = next(n for n in range(j + 1, len(lines)) if lines[n].strip().startswith('```'))
        new_tree = tree_lines(root)
        lines[j + 1:k] = new_tree
        tree_info = f'дерево: {len(new_tree)} строк (было {k - j - 1})'
    except StopIteration:
        tree_info = 'дерево: не найдено (пропущено)'

    src = nl.join(lines)
    with io.open(out, 'w', encoding='utf-8', errors='replace', newline='') as f:
        f.write(src)
    print(f'OK срез: {out}')
    print(f'  {tree_info}')
    print(f'  код: {cf}/{cl}, тесты: {tf}/{tl}, профили: {pf}/{pl}')


if __name__ == '__main__':
    main()