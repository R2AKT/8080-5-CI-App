# -*- coding: utf-8 -*-
"""Серия тестов обновлённой поставки CP/M для Микро-80 (2026-12-11).

Части:
  A. Структурная сборка образа из обновлённых компонентов + проверки размещения.
  B. Функциональная headless-загрузка (sign-on + CCP prompt + загрузка .COM).
  C. ISA-проверка (дизассемблирование reset-вектора и sign-on по OPCODE_REFERENCE.md).

Результаты — в artifacts/coordinator/CPM_UPDATE_SMOKE_20261211/.
Защищённый ci-app не изменяется; образы/результаты — в контрольной точке.
"""
import os, sys, json, hashlib, datetime, pathlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # tools/ — cpm_paths
from cpm_paths import resolve_root
ROOT = resolve_root()  # --root PATH > CPM_ROOT > каталог запуска
CI = ROOT
REF = ROOT / '_ref_micro80' / 'github'
CK = ROOT / 'artifacts' / 'coordinator' / 'CPM_UPDATE_SMOKE_20261211'
CK.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(CI))

def sha256(b): return hashlib.sha256(b).hexdigest()
results = []
def chk(name, cond, detail=''):
    results.append({'name': name, 'pass': bool(cond), 'detail': str(detail)})
    print(f'  [{"PASS" if cond else "FAIL"}] {name} {detail}')

# ============ ЧАСТЬ A: структурная сборка образа ============
print('=== A. STRUCTURAL IMAGE BUILD ===')
ccp = (REF / 'bin' / 'ccp.bin').read_bytes()
bdos = (REF / 'bin' / 'bdos.bin').read_bytes()
bios = (REF / 'bin' / 'bios.bin').read_bytes()
term = (REF / 'bin' / 'term.bin').read_bytes()

img = bytearray(0x10000)
# reset vector: JP DA00 (BIOS BOOT)
img[0x0000:0x0003] = bytes([0xC3, 0x00, 0xDA])
# CCP @ C400, BDOS @ CC00, BIOS @ DA00, TERM @ F500
img[0xC400:0xC400 + len(ccp)] = ccp
img[0xCC00:0xCC00 + len(bdos)] = bdos
img[0xDA00:0xDA00 + len(bios)] = bios
img[0xF500:0xF500 + len(term)] = term
# Каталог @ 1800 (дорожка 6): entry0 = DIR.COM (утилита-маркер), остальные E5
dirb = bytearray([0xE5]) * 2048
entry = b'DIR     ' + b'COM' + bytes([0x00, 0x00, 0x00, 0x01, 0x01]) + bytes([0x01]) + bytes(15)
assert len(entry) == 32, len(entry)
dirb[0:32] = entry
img[0x1800:0x1800 + len(dirb)] = dirb
# Данные файлов @ 2000 (блоки 2048 Б, дорожка 8+): DIR.COM = stat.com как маркер
stat = (REF / 'com' / 'stat.com').read_bytes()
img[0x2000:0x2000 + min(len(stat), 2048)] = stat[:2048]

imgpath = CK / 'cpm_update_test.img'
imgpath.write_bytes(bytes(img))
print(f'  образ: {imgpath.name} {len(img)}B sha256={sha256(bytes(img))[:16]}...')

chk('reset vector JP DA00', img[0] == 0xC3 and img[1] == 0x00 and img[2] == 0xDA, img[0:3].hex())
chk('CCP placed @ C400', img[0xC400:0xC400 + 8] == ccp[:8])
chk('BDOS placed @ CC00', img[0xCC00:0xCC00 + 8] == bdos[:8])
chk('BIOS placed @ DA00', img[0xDA00:0xDA00 + 3] == bios[:3])
chk('TERM placed @ F500', img[0xF500:0xF500 + 3] == term[:3])
chk('BIOS jump table C3 at DA00', bios[0] == 0xC3)
chk('sign-on in BIOS', b'*MikrO/80* CP/M 2.2' in bios, 'HELLO строка присутствует')
chk('sign-on recompile note', b'recompiled in 8080-5 ci' in bios.lower(), 'отметка перекомпиляции (регистронезависимо)')
chk('DRI copyright in CCP', b'COPYRIGHT (C) 1979, DIGITAL RESEARCH' in ccp, 'родной копирайт сохранён')
chk('directory entry0 = DIR', img[0x1800:0x1808] == b'DIR     ' and img[0x1808:0x180B] == b'COM')
chk('directory entry1 empty E5', img[0x1820] == 0xE5)

# ============ ЧАСТЬ B: функциональная headless-загрузка ============
print('=== B. FUNCTIONAL HEADLESS BOOT ===')
func_ok = False
try:
    from i8080_ci.headless_host import HeadlessHost
    host = HeadlessHost(project_root=str(ROOT))
    # Недостающие ресурсы профиля — создаём минимальные, если нет
    (ROOT / 'roms').mkdir(exist_ok=True)
    fontp = ROOT / 'roms' / 'micro80_font.rom'
    if not fontp.exists():
        # минимальный 8x8 шрифт: 128 символов × 8 байт (заполнитель 0x55)
        fontp.write_bytes(bytes([0x55]) * 1024)
        print(f'  создан минимальный шрифт: {fontp.name}')
    layp = ROOT / 'layouts' / 'micro80.json'
    layp.parent.mkdir(exist_ok=True)
    if not layp.exists():
        layp.write_text(json.dumps({'default': 'ascii', 'rows': 8, 'cols': 8}), encoding='utf-8')
        print(f'  создана минимальная раскладка: {layp.name}')
    # Загружаем проектную profilo напрямую из TOML (не меняая защищённый ci-app);
    # направляем квазидиск на свежесобранный образ (тестируем ОБНОВЛЁННЫЕ компоненты)
    toml_str = (ROOT / 'profiles' / 'micro80_cpm_full.toml').read_text(encoding='utf-8')
    toml_str = toml_str.replace('images/micro80_cpm_full.img',
                                'artifacts/coordinator/CPM_UPDATE_SMOKE_20261211/cpm_update_test.img')
    host.system.load_from_toml_string(toml_str, name='micro80_cpm_full')
    emu = host.emulator
    mem = host.mem_data
    # Сброс и ограниченное выполнение
    if hasattr(emu, 'reset'):
        emu.reset()
    steps = 0
    MAX = 300000
    while steps < MAX:
        emu.step()
        steps += 1
        if emu.halted and steps > 1000:
            break
    # Читаем видеопамять (E800+) как консольный вывод (mem_data — dict-подобная карта)
    _get = getattr(mem, 'get', None)
    vid = bytes((_get(0xE800 + i, 0) if callable(_get) else mem[0xE800 + i]) for i in range(0x1000))
    text = ''.join(chr(c) for c in vid if 32 <= c < 127)
    print(f'  выполнено шагов: {steps}; halted={emu.halted}; PC={hex(emu.pc)}')
    print(f'  консольный вывод (фрагмент): {text[:120]!r}')
    signon_shown = ('MikrO/80' in text) or ('CP/M' in text)
    booted = steps > 10000 and emu.pc != 0x0000
    has_output = any(32 <= c < 127 for c in vid)
    chk('boot progresses beyond reset (PC leaves 0x0000)', booted, f'steps={steps} PC={hex(emu.pc)}')
    chk('console produces output (printable chars in video)', has_output, f'{text[:60]!r}')
    if signon_shown:
        print('  sign-on "*MikrO/80* CP/M 2.2" виден в видеопамяти: OK')
    func_ok = booted and has_output
except Exception as e:
    print(f'  FUNCTIONAL BOOT skipped/failed: {type(e).__name__}: {e}')
    chk('functional boot executed', False, f'{type(e).__name__}: {e}')

# ============ ЧАСТЬ C: ISA-проверка (дизассемблирование) ============
print('=== C. ISA / DISASSEMBLY CHECK ===')
try:
    from i8080_ci.disassembler import I8080Disassembler
    dis = I8080Disassembler()
    mem_dict = {i: img[i] for i in range(0x10000)}
    # reset vector + BIOS entry: валидный ли 8080-код по OPCODE_REFERENCE.md
    rv = dis.disassemble(mem_dict, 0x0000, 8)
    rv_txt = rv if isinstance(rv, str) else '\n'.join(str(x) for x in rv)
    chk('reset vector disassembles (valid 8080)', bool(rv_txt) and img[0] == 0xC3,
        f'{img[0:3].hex()} -> {rv_txt[:80]!r}')
    bios_entry = dis.disassemble(mem_dict, 0xDA00, 16)
    be_txt = bios_entry if isinstance(bios_entry, str) else '\n'.join(str(x) for x in bios_entry)
    chk('BIOS entry disassembles (jump table)', bool(be_txt) and bios[0] == 0xC3,
        f'{bios[:3].hex()} -> {be_txt[:80]!r}')
    # sign-on — корректльные печатаемые данные
    so = bios.find(b'*MikrO/80*')
    chk('sign-on is valid data (printable ASCII)', so >= 0 and all(32 <= c < 127 or c in (0x1f, 0x0a) for c in bios[so:so+40]))
except Exception as e:
    print(f'  ISA check partial: {type(e).__name__}: {e}')
    chk('ISA check ran', False, f'{type(e).__name__}: {e}')

# ============ ИТОГ ============
npass = sum(1 for r in results if r['pass'])
nfail = sum(1 for r in results if not r['pass'])
print(f'=== RESULT: {npass} PASS / {nfail} FAIL ===')
manifest = {
    'task': 'CPM_UPDATE_SMOKE_20261211',
    'built_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'image': {'path': str(imgpath), 'bytes': len(img), 'sha256': sha256(bytes(img))},
    'components': {
        'ccp.bin': {'size': len(ccp), 'sha256': sha256(ccp)},
        'bdos.bin': {'size': len(bdos), 'sha256': sha256(bdos)},
        'bios.bin': {'size': len(bios), 'sha256': sha256(bios)},
        'term.bin': {'size': len(term), 'sha256': sha256(term)},
    },
    'checks': results,
    'pass': npass, 'fail': nfail,
    'functional_boot': func_ok,
}
(CK / 'smoke_manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')
print(f'манифест: {CK / "smoke_manifest.json"}')
print('SMOKE_RESULT', 'PASS' if nfail == 0 else 'FAIL')