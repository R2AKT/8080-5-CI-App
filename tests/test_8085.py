"""
Тесты поддержки Intel 8085.

Проверяют:
- Ассемблер: директивы .8080/.8085/.asm8080/.asm8085/CPU
- Ассемблер: cpu_type-aware мнемоники (SIM, RIM, недокументированные)
- Эмулятор: пересекающиеся опкоды 8080/8085
- Дизассемблер: cpu_type-aware таблица опкодов

Запуск: python tests/test_8085.py
"""
import sys
import os

os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from assemble8080.assembler import Assembler
from i8080_ci.disassembler import I8080Disassembler

passed = 0
failed = 0


def check(name, actual, expected):
    global passed, failed
    if actual == expected:
        print(f"  \u2705 {name}")
        passed += 1
    else:
        print(f"  \u274c {name}: ожидалось {expected}, получено {actual}")
        failed += 1


def asm(source, cpu=None):
    a = Assembler()
    if cpu:
        a.cpu_type = cpu
    return a.assemble(source)


# ============================================================
# ЧАСТЬ 1: АССЕМБЛЕР — директивы типа процессора
# ============================================================
print("=" * 60)
print(" ЧАСТЬ 1: Ассемблер — директивы CPU")
print("=" * 60)

r = asm(".8085\nSIM")
check(".8085: SIM собирается", r.success, True)
check(".8085: SIM = 0x30", bytes(r.binary), bytes([0x30]))

r = asm(".8085\nRIM")
check(".8085: RIM = 0x20", bytes(r.binary), bytes([0x20]))

r = asm(".asm8085\nSIM")
check(".asm8085: SIM = 0x30", bytes(r.binary), bytes([0x30]))

r = asm("SIM")
check("по умолчанию (i8080): SIM неизвестна", r.success, False)

r = asm("RIM")
check("по умолчанию (i8080): RIM неизвестна", r.success, False)

r = asm(".8080\nNOP*")
check(".8080: NOP* = 0x08", bytes(r.binary), bytes([0x08]))

r = asm("CPU 8085\nSIM")
check("CPU 8085: SIM = 0x30", bytes(r.binary), bytes([0x30]))

# ============================================================
# ЧАСТЬ 2: АССЕМБЛЕР — недокументированные 8085
# ============================================================
print()
print("=" * 60)
print(" ЧАСТЬ 2: Ассемблер — недокументированные 8085")
print("=" * 60)

r = asm(".8085\nDSUB")
check("8085: DSUB = 0x08", bytes(r.binary), bytes([0x08]))

r = asm(".8085\nARHL")
check("8085: ARHL = 0x10", bytes(r.binary), bytes([0x10]))

r = asm(".8085\nSHLX")
check("8085: SHLX = 0xD9", bytes(r.binary), bytes([0xD9]))

r = asm(".8085\nLHLX")
check("8085: LHLX = 0xED", bytes(r.binary), bytes([0xED]))

r = asm(".8085\nLDHI 55H")
check("8085: LDHI 55H = 28 55", bytes(r.binary), bytes([0x28, 0x55]))

r = asm(".8085\nJNK 1234H")
check("8085: JNK 1234H = DD 34 12", bytes(r.binary), bytes([0xDD, 0x34, 0x12]))

# 8085: RET* не должна быть доступна
r = asm(".8085\nRET*")
check("8085: RET* неизвестна", r.success, False)

# 8080: DSUB не должна быть доступна
r = asm("DSUB")
check("8080: DSUB неизвестна", r.success, False)

# ============================================================
# ЧАСТЬ 3: АССЕМБЛЕР — недокументированные 8080
# ============================================================
print()
print("=" * 60)
print(" ЧАСТЬ 3: Ассемблер — недокументированные 8080")
print("=" * 60)

r = asm("RET*")
check("8080: RET* = 0xD9", bytes(r.binary), bytes([0xD9]))

r = asm("CALL* 1234H")
check("8080: CALL* 1234H = DD 34 12", bytes(r.binary), bytes([0xDD, 0x34, 0x12]))

r = asm("JMP* 1234H")
check("8080: JMP* 1234H = CB 34 12", bytes(r.binary), bytes([0xCB, 0x34, 0x12]))

# ============================================================
# ЧАСТЬ 4: ЭМУЛЯТОР — пересекающиеся опкоды
# ============================================================
print()
print("=" * 60)
print(" ЧАСТЬ 4: Эмулятор — пересекающиеся опкоды")
print("=" * 60)

from PySide6.QtWidgets import QApplication
app = QApplication.instance() or QApplication(sys.argv)
from i8080_emulator import I8080Emulator


def make_emu(program, cpu_type="i8080", extra_mem=None):
    memory = {}
    for i, b in enumerate(program):
        memory[i] = b
    if extra_mem:
        memory.update(extra_mem)
    emu = I8080Emulator(memory)
    emu.cpu_type = cpu_type
    return emu


# 8085: SIM (0x30)
emu = make_emu([0x3E, 0x0F, 0x30], "i8085")
emu.run(10)
check("8085: SIM: irq_enabled_85", emu.irq_enabled_85, True)
check("8085: SIM: irq_mask", emu.irq_mask, 0x07)

# 8085: RIM (0x20) — новая раскладка: SID=бит7, pending=биты6-2, MSE=бит1, IFF1=бит0
emu = make_emu([0x3E, 0x0F, 0x30, 0x20], "i8085")
emu.run(10)
check("8085: RIM: MSE bit (bit1)", emu.a & 0x02, 0x02)
check("8085: RIM: no pending (bit6=0)", emu.a & 0x40, 0x00)
check("8085: RIM: IFF1=0 (bit0)", emu.a & 0x01, 0x00)

# 8085: RIM при ожидающем RST 7.5 (отличимо от TRAP)
emu = make_emu([], "i8085")
emu.irq_enabled_85 = True
emu.request_interrupt(0x3C)  # RST 7.5
emu._execute_rim()
check("8085: RIM: RST7.5 pending (bit4)", emu.a & 0x10, 0x10)
check("8085: RIM: any pending (bit6)", emu.a & 0x40, 0x40)
check("8085: RIM: TRAP not set (bit5=0)", emu.a & 0x20, 0x00)

# 8085: RIM при ожидающем TRAP
emu = make_emu([], "i8085")
emu.request_interrupt(0x24)  # TRAP
emu._execute_rim()
check("8085: RIM: TRAP pending (bit5)", emu.a & 0x20, 0x20)
check("8085: RIM: RST7.5 not set (bit4=0)", emu.a & 0x10, 0x00)

# 8085: приоритет прерываний — TRAP важнее RST 7.5 при любом порядке запроса
emu = make_emu([], "i8085")
emu.irq_enabled_85 = True  # MSE вкл — RST 7.5 запрашиваем
emu.request_interrupt(0x3C)  # сначала RST 7.5
emu.request_interrupt(0x24)  # затем TRAP
emu.interrupts_enabled = True
emu._handle_interrupt()
check("8085: priority: TRAP обработан первым (pc=0x0024)", emu.pc, 0x0024)

# 8085: сброс защёлки после обработки
emu = make_emu([], "i8085")
emu.irq_enabled_85 = True  # MSE вкл — RST 7.5 запрашиваем
emu.request_interrupt(0x3C)  # RST 7.5
emu.interrupts_enabled = True
emu._handle_interrupt()
check("8085: latch cleared after service (irq_pending=0)", emu.irq_pending, 0x00)
check("8085: RST7.5 -> pc=0x003C", emu.pc, 0x003C)

# 8085: DI — маскируемые прерывания не обрабатываются, остаются в очереди
emu = make_emu([], "i8085")
emu.irq_enabled_85 = True  # MSE вкл — RST 7.5 может запрашиваться
emu.interrupts_enabled = False  # DI
emu.request_interrupt(0x3C)  # RST 7.5
result = emu._handle_interrupt()
check("8085: DI: прерывание не обработано", result, False)
check("8085: DI: всё ещё в очереди", emu.has_pending_interrupt(), True)

# 8085: TRAP обрабатывается даже при DI
emu = make_emu([], "i8085")
emu.interrupts_enabled = False  # DI
emu.request_interrupt(0x24)  # TRAP
result = emu._handle_interrupt()
check("8085: DI: TRAP всё равно обработан", result, True)
check("8085: DI: TRAP -> pc=0x0024", emu.pc, 0x0024)

# 8085: DSUB (HL = HL - BC)
emu = make_emu([0x21, 0x00, 0x01, 0x01, 0x50, 0x00, 0x08, 0x76], "i8085")
emu.run(10)
check("8085: DSUB: HL = 0100-0050 = 00B0", emu.get_reg_pair('HL'), 0x00B0)

# 8085: ARHL (arithmetic right shift)
emu = make_emu([0x21, 0x00, 0x80, 0x10, 0x76], "i8085")
emu.run(10)
check("8085: ARHL: 8000h -> C000h", emu.get_reg_pair('HL'), 0xC000)

# 8085: SHLX ((BC) = HL)
emu = make_emu([0x01, 0x00, 0x40, 0x21, 0x34, 0x12, 0xD9, 0x76], "i8085")
emu.run(10)
check("8085: SHLX: mem[4000]=L", emu.read_byte(0x4000), 0x34)
check("8085: SHLX: mem[4001]=H", emu.read_byte(0x4001), 0x12)

# 8085: LHLX (HL = (BC))
emu = make_emu([0x01, 0x00, 0x40, 0x3E, 0x56, 0x32, 0x00, 0x40,
                0x3E, 0x78, 0x32, 0x01, 0x40, 0xED, 0x76], "i8085")
emu.run(20)
check("8085: LHLX: HL = (BC) = 7856h", emu.get_reg_pair('HL'), 0x7856)

# Пересекающийся опкод 0x08: на 8080 NOP, на 8085 DSUB
emu80 = make_emu([0x21, 0x00, 0x01, 0x01, 0x50, 0x00, 0x08, 0x76], "i8080")
emu80.run(10)
check("8080: 0x08 NOP (HL=0100)", emu80.get_reg_pair('HL'), 0x0100)

emu85 = make_emu([0x21, 0x00, 0x01, 0x01, 0x50, 0x00, 0x08, 0x76], "i8085")
emu85.run(10)
check("8085: 0x08 DSUB (HL=00B0)", emu85.get_reg_pair('HL'), 0x00B0)

# 8080: 0xCB = JMP a16 (недокументированный)
emu = make_emu([0x3E, 0x11, 0x3E, 0x22, 0xCB, 0x02, 0x00, 0x76], "i8080")
emu.run(10)
check("8080: 0xCB JMP (A=22h)", emu.a, 0x22)

# 8080: 0xD9 = RET (недокументированный)
emu = make_emu([0x31, 0x00, 0x50, 0x01, 0x00, 0x40, 0xC5, 0xD9, 0x76],
               "i8080", extra_mem={0x4000: 0x76})
emu.run(10)
check("8080: 0xD9 RET (halted)", emu.halted, True)

# 8080: 0xDD = CALL a16 (недокументированный)
emu = make_emu([0x3E, 0x11, 0xDD, 0x08, 0x00, 0x3E, 0x33, 0x76,
                0x3E, 0x22, 0xC9], "i8080")
emu.run(20)
check("8080: 0xDD CALL then RET (A=33h)", emu.a, 0x33)

# ============================================================
# ЧАСТЬ 5: ДИЗАССЕМБЛЕР — cpu_type-aware таблица
# ============================================================
print()
print("=" * 60)
print(" ЧАСТЬ 5: Дизассемблер — cpu_type-aware")
print("=" * 60)

d80 = I8080Disassembler(cpu_type="i8080")
check("8080 disasm: 0x08 = NOP*", d80.table[0x08][1], "NOP*")
check("8080 disasm: 0x20 = NOP*", d80.table[0x20][1], "NOP*")
check("8080 disasm: 0xD9 = RET*", d80.table[0xD9][1], "RET*")

d85 = I8080Disassembler(cpu_type="i8085")
check("8085 disasm: 0x30 = SIM", d85.table[0x30][1], "SIM")
check("8085 disasm: 0x20 = RIM", d85.table[0x20][1], "RIM")
check("8085 disasm: 0x08 = DSUB", d85.table[0x08][1], "DSUB")
check("8085 disasm: 0xD9 = SHLX", d85.table[0xD9][1], "SHLX")
check("8085 disasm: 0xED = LHLX", d85.table[0xED][1], "LHLX")

# set_cpu_type
d = I8080Disassembler(cpu_type="i8080")
d.set_cpu_type("i8085")
check("disasm set_cpu_type: 0x30 = SIM", d.table[0x30][1], "SIM")
d.set_cpu_type("i8080")
check("disasm set_cpu_type back: 0x20 = NOP*", d.table[0x20][1], "NOP*")

# ============================================================
# РЕЗУЛЬТАТ
# ============================================================
print()
print("=" * 60)
print(f" РЕЗУЛЬТАТ: {passed} пройдено, {failed} провалено")
print("=" * 60)
if failed == 0:
    print(" \u2705 ВСЕ ТЕСТЫ 8085 ПРОЙДЕНЫ!")
else:
    print(" \u274c ЕСТЬ ПРОВАЛЫ")
    sys.exit(1)
