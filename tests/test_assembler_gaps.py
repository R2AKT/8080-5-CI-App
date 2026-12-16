"""
Постоянный тест: пробелы ассемблера 8080-ci из рабочего использования (2026-12-15).

Проверяет 5 замечаний:
  1. IFNDEF/SET/BINCLUDE поддерживаются;
  2. инлайн-комментарий после голого IF не ломает вычисление условия;
  3. IF по EQU-символу ассемблера вычисляется (предскан EQU-литералов);
  4. hex с суффиксом H без ведущей цифры (C3H) парсится;
  5. заполнение DS зависит от #target (bin->0x00, rom->0xFF), явный fill перекрывает.

Запуск: python tests/test_assembler_gaps.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

from assemble8080.assembler import assemble, parse_number

passed = 0
failed = 0


def check(name, actual, expected):
    global passed, failed
    if actual == expected:
        print(f"  ✅ {name}")
        passed += 1
    else:
        print(f"  ❌ {name}: ожидалось {expected!r}, получено {actual!r}")
        failed += 1


def section(t):
    print("\n" + "=" * 60)
    print(t)
    print("-" * 60)


# --- 1. parse_number: суффиксы H/B/Q/D и префикс 0x ---
section("1. parse_number: числовые литералы с суффиксами")
check("C3H -> 0xC3 (без ведущей цифры)", parse_number('C3H'), 0xC3)
check("0C3H -> 0xC3", parse_number('0C3H'), 0xC3)
check("FFH -> 0xFF", parse_number('FFH'), 0xFF)
check("255 -> 255", parse_number('255'), 255)
check("255D -> 255", parse_number('255D'), 255)
check("101101B -> 45", parse_number('101101B'), 45)
check("177Q -> 127", parse_number('177Q'), 127)
check("0x1F -> 31", parse_number('0x1F'), 31)

# --- 2. DB с H-суффиксом без ведущей цифры (путь выражений операнда) ---
section("2. DB C3H / 255D / 101101B / 177Q в операндах")
r = assemble('        .asm8080\n        DB C3H\n        END\n')
check("DB C3H: success", r.success, True)
check("DB C3H == 0xC3", r.binary, bytes([0xC3]))
r = assemble('        .asm8080\n        DB 255D, 101101B, 177Q\n        END\n')
check("DB 255D,101101B,177Q == FF 2D 7F", r.binary, bytes([0xFF, 0x2D, 0x7F]))

# --- 3. IFNDEF / IFDEF / SET / BINCLUDE ---
section("3. IFNDEF/IFDEF/SET/BINCLUDE")
tmp = tempfile.mkdtemp()
bin_path = os.path.join(tmp, 'data.bin').replace('\\', '/')
with open(os.path.join(tmp, 'data.bin'), 'wb') as f:
    f.write(bytes([0xDE, 0xAD, 0xBE, 0xEF]))
src = f'''        .asm8080
        IFNDEF VERSION
VER     EQU 1
        ENDIF
        SET DEBUG=1
        IF DEBUG
        DB C3H
        ENDIF
        BINCLUDE {bin_path}
        END
'''
r = assemble(src)
check("IFNDEF+SET+BINCLUDE: success", r.success, True)
check("BINCLUDE: данные DE AD BE EF в бинаре",
      bytes([0xDE, 0xAD, 0xBE, 0xEF]) in r.binary, True)
check("SET DEBUG=1 + IF DEBUG: ветвь включена", bytes([0xC3]) in r.binary, True)

src2 = '''        .asm8080
        #define VERSION 1
        IFNDEF VERSION
        DB 11H
        ENDIF
        IFDEF VERSION
        DB 22H
        ENDIF
        END
'''
r2 = assemble(src2)
check("IFDEF VERSION: ветвь включена (22H)", bytes([0x22]) in r2.binary, True)
check("IFNDEF VERSION: ветвь отключена (нет 11H)", bytes([0x11]) in r2.binary, False)

# --- 4. IF с инлайн-комментарием и EQU-символом ---
section("4. IF с инлайн-комментарием / EQU-символом")
src3 = '''        .asm8080
        IF 1 ; инлайн-комментарий
        DB C3H
        ENDIF
        IF 0 ; ложная ветвь
        DB 99H
        ENDIF
        END
'''
r3 = assemble(src3)
check("IF 1 ;comment: ветвь включена", bytes([0xC3]) in r3.binary, True)
check("IF 0 ;comment: ветвь отключена", bytes([0x99]) in r3.binary, False)

src4 = '''        .asm8080
VER     EQU 1
        IF VER
        DB C3H
        ENDIF
        END
'''
r4 = assemble(src4)
check("IF VER (EQU-символ): ветвь включена", bytes([0xC3]) in r4.binary, True)

# --- 5. DS fill по #target ---
section("5. Заполнение DS зависит от #target")
r5 = assemble('        .asm8080\n        DB 21H\n        DS 4\n        DB 3AH\n        END\n')
check("bin (по умолчанию): DS заполнен 0x00",
      r5.binary, bytes([0x21, 0x00, 0x00, 0x00, 0x00, 0x3A]))
r6 = assemble('        .asm8080\n#target rom\n        DB 21H\n        DS 4\n        DB 3AH\n        END\n')
check("rom: DS заполнен 0xFF",
      r6.binary, bytes([0x21, 0xFF, 0xFF, 0xFF, 0xFF, 0x3A]))
r7 = assemble('        .asm8080\n#target rom\n        DS 3, 55H\n        END\n')
check("DS 3,55H: явный fill перекрывает #target",
      r7.binary, bytes([0x55, 0x55, 0x55]))

print("\n" + "=" * 60)
print(f"ИТОГ: {passed} passed, {failed} failed")
print("=" * 60)
# --- 6. Раунд 2: SET+комментарий, !=, hex, snapshot, IFDEF-регистр, include+EQU ---
section("6. Препроцессор: раунд 2 (SET/IF/IFDEF/include)")

# 6.1 SET с инлайн-комментарием
src = '''        .asm8080
        SET FLAG = 1 ; инлайн-комментарий
        IF FLAG
        DB 11
        ELSE
        DB 22
        ENDIF
        END
'''
r = assemble(src)
check("SET с комментарием: success", r.success, True)
check("SET с комментарием: IF FLAG -> DB 11 (0x0B)", bytes([0x0B]) in r.binary, True)
check("SET с комментарием: ветвь ELSE отключена", bytes([0x16]) not in r.binary, True)

# 6.2 C-оператор != в IF
src = '''        .asm8080
        IF 2 != 1
        DB 11
        ELSE
        DB 22
        ENDIF
        END
'''
r = assemble(src)
check("IF 2 != 1: success", r.success, True)
check("IF 2 != 1: ветвь включена (0x0B)", bytes([0x0B]) in r.binary, True)

# 6.3 hex-суффикс H в условии IF (в т.ч. ведущая цифра)
r = assemble('        .asm8080\nIF C3H\nDB 11\nELSE\nDB 22\nENDIF\nEND\n')
check("IF C3H: hex в условии -> ветвь включена", r.success and bytes([0x0B]) in r.binary, True)
r = assemble('        .asm8080\nIF 0FFH\nDB 11\nELSE\nDB 22\nENDIF\nEND\n')
check("IF 0FFH: hex с ведущим нулём -> ветвь включена", r.success and bytes([0x0B]) in r.binary, True)

# 6.4 SET snapshot-семантика: Y фиксируется на момент SET
src = '''        .asm8080
        SET X = 1
        SET Y = X + 1
        SET X = 9
        IF Y = 2
        DB 11
        ELSE
        DB 22
        ENDIF
        END
'''
r = assemble(src)
check("SET snapshot: Y = X+1 зафиксировано (X=9 не влияет)",
      r.success and bytes([0x0B]) in r.binary, True)

# 6.5 IFDEF видит #define любого регистра
src = '''        .asm8080
        #define Debug 1
        IFDEF debug
        DB 11
        ELSE
        DB 22
        ENDIF
        END
'''
r = assemble(src)
check("IFDEF debug (смешанный регистр #define): ветвь включена",
      r.success and bytes([0x0B]) in r.binary, True)

# 6.6 EQU из #include виден условиям основного файла
d = tempfile.mkdtemp()
with open(os.path.join(d, 'conf.inc'), 'w', encoding='utf-8') as f:
    f.write('FLAG EQU 1\n')
with open(os.path.join(d, 'main.asm'), 'w', encoding='utf-8') as f:
    f.write('        .asm8080\n#include "conf.inc"\nIF FLAG\nDB 11\nELSE\nDB 22\nENDIF\nEND\n')
r = assemble(open(os.path.join(d, 'main.asm'), encoding='utf-8').read(),
             filename=os.path.join(d, 'main.asm'))
check("include: EQU из включённого файла виден IF",
      r.success and bytes([0x0B]) in r.binary, True)

sys.exit(1 if failed else 0)