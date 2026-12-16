"""Копирование обновлённой поставки CP/M в _ref_micro80/github/ и пересборка манифеста.
Изменения: sign-on BIOS_HELLO=1 + HELLO с отметкой перекомпиляции; comheader без MS-DOS-вставки;
добавлены все обязательные программы (PIP/ED/SUBMIT/LOAD/ASM/DDT/SYSGEN + адресные/терминальные варианты)."""
import hashlib, json, os, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root, require_dir
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

CLONE = str(require_dir(resolve_root(), 'CPM_CANONICAL_CLONE', 'micro-80-cpm-git', '../micro-80-cpm-git'))
REF = str(resolve_root() / '_ref_micro80' / 'github')  # --root PATH > CPM_ROOT > каталог запуска

# Что копируем: (src_rel, dst_rel)
copies = []
# Ядро + варианты + терминалы + DDT (bin) — без промежуточных bin.bin и AS*-*.bin
for name in ['bios.bin', 'bdos.bin', 'ccp.bin', 'loader.bin', 'term.bin',
             'biosDB00.bin', 'bdosCD00.bin', 'ccpC500.bin',
             'vt52term.bin', 'vt52termf600.bin', 'monterm.bin',
             'DDT0MOV.bin', 'DDT1ASM.bin', 'DDT2MON.bin']:
    copies.append((os.path.join('bin', name), os.path.join('bin', name)))
# Все 13 .COM
for name in ['asm.com', 'BASIC.COM', 'ch.com', 'dump.com', 'ed.com', 'load.com',
             'pip.com', 'power.com', 'pwretool.com', 'romdisk.com', 'stat.com',
             'submit.com', 'sysgen.com']:
    copies.append((os.path.join('com', name), os.path.join('com', name)))
# Изменённые/новые источники и конфиг
copies.append((os.path.join('inc', 'cfg.inc'), os.path.join('inc', 'cfg.inc')))
copies.append((os.path.join('src', 'bios', 'bios.asm'), os.path.join('src', 'bios', 'bios.asm')))
copies.append((os.path.join('src', 'comheader', 'comheader.asm'), os.path.join('src', 'comheader', 'comheader.asm')))

ncop = 0
for src, dst in copies:
    s = os.path.join(CLONE, src)
    d = os.path.join(REF, dst)
    if not os.path.exists(s):
        print(f'  ПРОПУСК (нет в клоне): {src}')
        continue
    os.makedirs(os.path.dirname(d), exist_ok=True)
    shutil.copy2(s, d)
    ncop += 1
print(f'Скопировано файлов: {ncop}')

# Пересборка манифеста по фактическому содержимому _ref_micro80/github/
files = {}
for root, dirs, fnames in os.walk(REF):
    dirs.sort()
    for fn in sorted(fnames):
        if fn == 'manifest.json':
            continue
        p = os.path.join(root, fn)
        rel = os.path.relpath(p, REF).replace(os.sep, '/')
        d = open(p, 'rb').read()
        files[rel] = {'size': len(d), 'sha256': hashlib.sha256(d).hexdigest()}

man = {
    'revision': '58eef42275a7a3beea98d4c4b96c431d0a8e63fc',
    'files': dict(sorted(files.items())),
    'provenance': {
        'source_repo': 'https://github.com/prokushev/micro-80-cpm',
        'source_revision': '58eef42275a7a3beea98d4c4b96c431d0a8e63fc',
        'canonical_clone': CLONE,
        'local_update': ('2026-12-11: восстановлен sign-on BIOS_HELLO=1 (HELLO: "*MikrO/80* CP/M 2.2" '
                         '+ отметка "Recompiled in 8080-5 CI project (c) R2AKT"); удалена MS-DOS-вставка '
                         'из comheader.asm (plain COM по 0100H); добавлены все обязательные программы '
                         'поставки (STAT/PIP/ED/SUBMIT/LOAD/ASM/DDT/SYSGEN + адресные и терминальные варианты). '
                         'Родные копирайты сохранены: CCP — "COPYRIGHT (C) 1979, DIGITAL RESEARCH".'),
        'note': ('Канонический источник — git-клон в xerj-data. Документация .md в UTF-8. '
                 'Бинарники пересобраны из исходников клана штатным make.cmd (exit 0).'),
        'updated': '2026-12-11',
    },
}
json.dump(man, open(os.path.join(REF, 'manifest.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=2)
print(f'Манифест пересобран, файлов: {len(files)}')