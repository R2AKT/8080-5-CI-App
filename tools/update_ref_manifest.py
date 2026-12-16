"""Обновление _ref_micro80/github/manifest.json: фактические sha256/size локальных
файлов + поле provenance. Эталон репозитория — git-клон upstream (CPM_CANONICAL_CLONE)."""
import hashlib, json, os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root, optional_dir

REF = str(resolve_root() / '_ref_micro80' / 'github')  # --root PATH > CPM_ROOT > каталог запуска
man = json.load(open(os.path.join(REF, 'manifest.json'), encoding='utf-8'))
for rel in sorted(man['files']):
    p = os.path.join(REF, rel.replace('/', os.sep))
    d = open(p, 'rb').read()
    man['files'][rel]['size'] = len(d)
    man['files'][rel]['sha256'] = hashlib.sha256(d).hexdigest()
# Добавить появившиеся файлы, ещё не попавшие в манифест (напр. inc/vt52term.inc).
for sub in ('src', 'inc', 'bin'):
    for root, _dirs, fs in os.walk(os.path.join(REF, sub)):
        for fn in fs:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, REF).replace(os.sep, '/')
            if rel not in man['files']:
                d = open(full, 'rb').read()
                man['files'][rel] = {'size': len(d), 'sha256': hashlib.sha256(d).hexdigest()}
_clone = optional_dir(resolve_root(), 'CPM_CANONICAL_CLONE', 'micro-80-cpm-git', '../micro-80-cpm-git')
man['provenance'] = {
    'source_repo': 'https://github.com/prokushev/micro-80-cpm',
    'source_revision': man.get('revision'),
    'canonical_clone': str(_clone) if _clone else 'не задан (CPM_CANONICAL_CLONE)',
    # Сохраняем подробное локальное описание предыдущего обновления (если было),
    # чтобы не потерять историю локальной пересборки.
    'local_update': man.get('provenance', {}).get('local_update'),
    'local_patch': ('2026-12-15: исправлен дефект CCP staddr (неизвестная команда). '
                    'bin/ccp.bin: файл offset 0x245 (адрес C645, fillfcb) — '
                    'STA C48Ah (32 8A C4) заменено на SHLD C48Ah (22 8A C4): staddr '
                    'теперь хранит АДРЕС первого непробельного символа команды, а не '
                    'символ; comerr печатает имя команды из combuf вместо мусора из ROM. '
                    'Размер ccp.bin не изменился (1913 Б). Аналогичный класс дефекта '
                    'присут в bin/ccpC500.bin (STA 008Ah @0x245, база ~0x0100) — не '
                    'используется в поставочном образе; патч на него не переносился '
                    'без проверки её адресации. Пересобранные образы (cpm_packed.img) '
                    'содержат пропатченный CCP (C645 == 22 8A C4).'),
    'local_rebuild_intel8080': ('2026-12-15: исходники src/{bios,comheader,monterm,vt52term} '
                                'конвертированы в мнемоники Intel 8080 (строго по OPCODE_REFERENCE.md); '
                                'bin/{bios,biosDB00,monterm,vt52term,vt52termf600} пересобраны из новых '
                                'исходников тулчейном 8080-ci (assemble8080) с перекрёстной проверкой '
                                'asw+p2bin канонического клона — побайтово идентично. bios содержит HELLO '
                                'верхним регистром (RECOMPILED IN 8080-5 CI PROJECT (C) R2AKT) для английской '
                                'кодировки Микро-80. Добавлен inc/vt52term.inc (векторная таблица терминала, '
                                'INCLUDE-ится из bios.asm). Инструмент: tools/rebuild_bins_from_intel.py; '
                                'верификация: tools/verify_intel_conversion.py.'),
    'note': ('Локальная выборка частично переконвертирована: документация .md в UTF-8 '
             '(перевод), некоторые .COM могут отличаться байтами от репозитория. '
             'Канонический источник — git-клон в xerj-data.'),
    'updated': '2026-12-15',
}
json.dump(man, open(os.path.join(REF, 'manifest.json'), 'w', encoding='utf-8'),
          ensure_ascii=False, indent=2)
print('manifest обновлён, файлов:', len(man['files']))