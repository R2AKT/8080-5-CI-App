"""
Тест квазидиска Микро-80 (электронный "квазидиск" из МПSiC №4, 1984).

Проверяется (только Intel 8080, опкоды сверены с OPCODE_REFERENCE.md):
  1. QuasiDisk (unit): все 8 масок FE/FD/FB/F7/EF/DF/BF/7F -> банки 0..7,
     FF отключает перенаправление, маски с несколькими нулевыми битами
     (детерминированное соглашение симулятора), reset (маска->FF, RAM сохраняется),
     предзаполнение/чтение/запись банков и секторов.
  2. MemoryBus (opt-in маршрутизация): при включённой маршрутизации стековые
     циклы идут в банк, обычные чтения/записи — в основную карту даже при
     выбранном банке; при выключенной — поведение прежнее (read_stack==read).
  3. CPU+шина+квазидиск (интеграция): передача целого 128-байтового сектора
     по схеме BIOS (PUSH/POP на стороне квазидиска, MOV на стороне основной RAM):
       WRITE: LXI SP,0x2080; LXI HL,0x307F; MVI B,0x40; цикл{MOV D,M;DCX H;
              MOV E,M;DCX H;PUSH DE;DCR B;JNZ}; OUT 40h,FF; восстановление SP.
       READ:  LXI SP,0x2000; LXI HL,0x3000; MVI B,0x40; цикл{POP DE;MOV M,E;
              INX H;MOV M,D;INX H;DCR B;JNZ}; OUT 40h,FF; восстановление SP.
     Проверка точных байт, неизменности соседних областей и восстановления SP.
  4. CPU: обычный доступ (MOV M,A / MOV A,M / выборка инструкций) в основную
     карту при активном банке; XTHL; сохранение PC при прерывании — в банк.
  5. Профиль micro80_cpm_full загружается штатно и содержит quasi_disk.

Запуск: python tests/test_quasi_disk.py
"""
import os
import sys

# Устойчивый UTF-8 вывод при автономном запуске (✅/❌ не в cp1251).
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# QApplication нужен для сигналов QObject (headless, offscreen).
try:
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
except Exception:
    _app = None

from modules.memory.memory_bus import MemoryBus, RAMRegion
from modules.io.quasi_disk import QuasiDisk
from modules.system import _IOPortsAdapter
from i8080_emulator import I8080Emulator

passed = 0
failed = 0


def check(name, actual, expected):
    global passed, failed
    if actual == expected:
        print(f"  \u2705 {name}")
        passed += 1
    else:
        print(f"  \u274c {name}: ожидалось {expected!r}, получено {actual!r}")
        failed += 1


def section(title):
    print("\n" + "=" * 60)
    print(title)
    print("-" * 60)


# =====================================================================
# Машинный код программ (Intel 8080, опкоды по OPCODE_REFERENCE.md)
# =====================================================================

# WRITE: источник 0x3000..0x307F -> банк 0 (сектор 0x2000..0x207F).
# Схема BIOS WRITE: D=(HL); DEC HL; E=(HL); DEC HL; PUSH DE; DEC B; JNZ.
# Сохранение/восстановление SP через SHLD/LHLD/SPHL (аналог OLDSP в BIOS).
WRITE_PROG = [
    0x21, 0x00, 0x00,   # 0100: LXI H,0x0000
    0x39,               # 0103: DAD SP          (HL = SP)
    0x22, 0x80, 0x01,   # 0104: SHLD 0x0180     (сохранить SP)
    0x31, 0x80, 0x20,   # 0107: LXI SP,0x2080   (верх стека сектора)
    0x3E, 0xFE,         # 010A: MVI A,0xFE      (маска: банк 0)
    0xD3, 0x40,         # 010C: OUT 0x40        (выбрать банк 0)
    0x21, 0x7F, 0x30,   # 010E: LXI HL,0x307F   (конец источника)
    0x06, 0x40,         # 0111: MVI B,0x40      (счётчик 64)
    # --- цикл @0x0113 ---
    0x56,               # 0113: MOV D,M         (D = [HL])
    0x2B,               # 0114: DCX H
    0x5E,               # 0115: MOV E,M         (E = [HL])
    0x2B,               # 0116: DCX H
    0xD5,               # 0117: PUSH D          (PUSH DE -> банк)
    0x05,               # 0118: DCR B
    0xC2, 0x13, 0x01,   # 0119: JNZ 0x0113
    # --- завершение ---
    0x3E, 0xFF,         # 011C: MVI A,0xFF
    0xD3, 0x40,         # 011E: OUT 0x40        (отключить перенаправление)
    0x2A, 0x80, 0x01,   # 0120: LHLD 0x0180     (HL = сохранённый SP)
    0xF9,               # 0123: SPHL            (восстановить SP)
    0x76,               # 0124: HLT
]

# READ: банк 0 (сектор 0x2000..0x207F) -> приёмник 0x3000..0x307F.
# Схема BIOS READ: POP DE; (HL),E; INC HL; (HL),D; INC HL; DEC B; JNZ.
READ_PROG = [
    0x21, 0x00, 0x00,   # 0400: LXI H,0x0000
    0x39,               # 0403: DAD SP
    0x22, 0x80, 0x04,   # 0404: SHLD 0x0480     (сохранить SP)
    0x31, 0x00, 0x20,   # 0407: LXI SP,0x2000   (низ стека сектора)
    0x3E, 0xFE,         # 040A: MVI A,0xFE      (маска: банк 0)
    0xD3, 0x40,         # 040C: OUT 0x40        (выбрать банк 0)
    0x21, 0x00, 0x30,   # 040E: LXI HL,0x3000   (приёмник)
    0x06, 0x40,         # 0411: MVI B,0x40      (счётчик 64)
    # --- цикл @0x0413 ---
    0xD1,               # 0413: POP D           (POP DE <- банк)
    0x73,               # 0414: MOV M,E         ([HL] = E)
    0x23,               # 0415: INX H
    0x72,               # 0416: MOV M,D         ([HL] = D)
    0x23,               # 0417: INX H
    0x05,               # 0418: DCR B
    0xC2, 0x13, 0x04,   # 0419: JNZ 0x0413
    # --- завершение ---
    0x3E, 0xFF,         # 041C: MVI A,0xFF
    0xD3, 0x40,         # 041E: OUT 0x40        (отключить)
    0x2A, 0x80, 0x04,   # 0420: LHLD 0x0480
    0xF9,               # 0423: SPHL            (восстановить SP)
    0x76,               # 0424: HLT
]

# Обычный доступ при активном банке: MOV M,A / MOV A,M -> основная карта.
NORMAL_PROG = [
    0x3E, 0xFE,         # 0100: MVI A,0xFE      (банк 0)
    0xD3, 0x40,         # 0102: OUT 0x40
    0x21, 0x00, 0x30,   # 0103: LXI HL,0x3000
    0x3E, 0x55,         # 0106: MVI A,0x55
    0x77,               # 0108: MOV M,A         (обычная запись -> осн. карта)
    0x3E, 0x00,         # 0109: MVI A,0x00      (сбросить A)
    0x7E,               # 010B: MOV A,M         (обычное чтение -> осн. карта)
    0x76,               # 010C: HLT
]

# XTHL при активном банке: обмен HL со стеком (банк).
XTHL_PROG = [
    0x3E, 0xFE,         # 0100: MVI A,0xFE      (банк 0)
    0xD3, 0x40,         # 0102: OUT 0x40
    0x31, 0x80, 0x20,   # 0103: LXI SP,0x2080
    0x21, 0xCD, 0xAB,   # 0106: LXI H,0xABCD    (H=0xAB, L=0xCD)
    0xE3,               # 0109: XTHL            (обмен [SP]<->HL)
    0x76,               # 010A: HLT
]


def make_harness():
    """Собрать шину + основную RAM + квазидиск + CPU (opt-in маршрутизация)."""
    bus = MemoryBus()
    ram = RAMRegion(0x0000, 0xFFFF, name="main_ram")
    bus.register_memory(ram)
    qd = QuasiDisk(base_port=0x40, name="QuasiDisk")
    qd.register_to_bus(bus)  # порт 0x40 + включение стековой маршрутизации
    emu = I8080Emulator({})
    emu.memory_bus = bus
    emu.io_ports = _IOPortsAdapter(bus)
    return bus, ram, qd, emu


def load_prog(ram, addr, prog):
    for i, b in enumerate(prog):
        ram.write((addr + i) & 0xFFFF, b)


def run_program(emu, pc, sp, max_instr=100000):
    emu.halted = False
    emu.pc = pc & 0xFFFF
    emu.sp = sp & 0xFFFF
    emu.cycles = 0
    emu.run(max_instr)


def read_mem(ram, addr):
    return ram.read(addr & 0xFFFF)


# =====================================================================
section("1. QuasiDisk (unit): маски, банки, reset, FF, соглашение о битах")
# =====================================================================
qd = QuasiDisk(base_port=0x40, name="QuasiDisk")

# 1.1 Все восемь документированных масок выбирают банк 0..7.
expected_masks = {0xFE: 0, 0xFD: 1, 0xFB: 2, 0xF7: 3,
                  0xEF: 4, 0xDF: 5, 0xBF: 6, 0x7F: 7}
for mask, bank in expected_masks.items():
    check(f"маска {mask:02X} -> банк {bank}", qd.select_bank_for_mask(mask), bank)

# 1.2 FF отключает перенаправление.
check("маска FF -> перенаправление выкл (None)", qd.select_bank_for_mask(0xFF), None)

# 1.3 Несколько нулевых бит: аппаратно не описано; симулятор выбирает
#     младший нулевой бит (детерминированное соглашение). 0xFC -> биты 0,1 -> банк 0.
check("маска FC (биты 0,1) -> банк 0 (соглашение: младший нулевой бит)",
      qd.select_bank_for_mask(0xFC), 0)
check("маска F0 (биты 0..3) -> банк 0 (соглашение)",
      qd.select_bank_for_mask(0xF0), 0)

# 1.4 io_write/io_read порта 0x40 управляют маской.
qd.io_write(0x40, 0xFB)
check("io_write(0x40,0xFB) -> get_mask", qd.get_mask(), 0xFB)
check("io_read(0x40) возвращает маску", qd.io_read(0x40), 0xFB)
qd.io_write(0x40, 0xFF)
check("io_write(0x40,0xFF) -> маска FF", qd.get_mask(), 0xFF)

# 1.5 reset: маска -> 0xFF, содержимое банков СОХРАНЯЕТСЯ.
qd.load_bank(3, bytes(range(64)))
qd.set_mask(0xEF)
qd.reset()
check("reset -> маска 0xFF", qd.get_mask(), 0xFF)
check("reset -> банк 3 сохранён (bytes[0]=0)", qd.read_bank(3, 0), 0x00)
check("reset -> банк 3 сохранён (bytes[63]=63)", qd.read_bank(3, 63), 63)

# 1.6 clear_banks полностью очищает банки.
qd.clear_banks()
check("clear_banks -> банк 3 пуст", qd.read_bank(3, 0), 0x00)
check("clear_banks -> все банки пусты",
      [len(b) for b in qd.banks], [0] * qd.num_banks)

# 1.7 read_sector/write_sector (128 байт по схеме НГМД).
sector = bytes((i * 3 + 1) & 0xFF for i in range(128))
qd.write_sector(2, 0x0400, sector)
check("write_sector/read_sector roundtrip",
      bytes(qd.read_sector(2, 0x0400, 128)), sector)

# =====================================================================
section("2. MemoryBus: opt-in маршрутизация стековых циклов")
# =====================================================================
bus, ram, qd, emu = make_harness()

# 2.1 Маршрутизация включена после register_to_bus.
check("stack_cycle_routing_enabled после register_to_bus",
      bus.stack_cycle_routing_enabled, True)

# 2.2 При выбранном банке стековая запись идёт в банк, а не в основную карту.
qd.set_mask(0xFD)  # банк 1
ram.write(0x1234, 0x00)  # sentinel в основной карте
bus.write_stack(0x1234, 0x5A)
check("write_stack при банке 1 -> банк 1", qd.read_bank(1, 0x1234), 0x5A)
check("write_stack при банке 1 -> основная карта не тронута",
      ram.read(0x1234), 0x00)
bus.read_stack(0x1234)  # не должно падать
check("read_stack при банке 1 читает банк", qd.read_bank(1, 0x1234), 0x5A)

# 2.3 Все 8 масок: write_stack -> соответствующий банк (изоляция банков).
bus2, ram2, qd2, _ = make_harness()
mask_to_bank = {0xFE: 0, 0xFD: 1, 0xFB: 2, 0xF7: 3,
                0xEF: 4, 0xDF: 5, 0xBF: 6, 0x7F: 7}
for mask, bank in mask_to_bank.items():
    qd2.set_mask(mask)
    val = 0xA0 + bank
    bus2.write_stack(0x2000, val)
    check(f"маска {mask:02X}: write_stack -> банк {bank}",
          qd2.read_bank(bank, 0x2000), val)
# Изоляция: остальные банки по адресу 0x2000 не получили это значение.
for bank in range(8):
    others = [qd2.read_bank(b, 0x2000) for b in range(8) if b != bank]
    check(f"изоляция банка {bank}: другие банки != {0xA0 + bank}",
          all(v != 0xA0 + bank for v in others), True)

# 2.4 FF: write_stack -> основная карта (перенаправление выкл).
qd2.set_mask(0xFF)
ram2.write(0x3000, 0x00)
bus2.write_stack(0x3000, 0x77)
check("FF: write_stack -> основная карта", ram2.read(0x3000), 0x77)
check("FF: банки не тронуты (банк 0 пуст)", qd2.read_bank(0, 0x3000), 0x00)

# 2.5 Выключенная маршрутизация: read_stack==read, write_stack==write (прежнее поведение).
bus_off = MemoryBus()
ram_off = RAMRegion(0x0000, 0xFFFF, name="ram_off")
bus_off.register_memory(ram_off)
check("по умолчанию маршрутизация выключена",
      bus_off.stack_cycle_routing_enabled, False)
bus_off.write_stack(0x0100, 0x42)
check("выкл: write_stack == write (основная карта)", ram_off.read(0x0100), 0x42)
check("выкл: read_stack == read", bus_off.read_stack(0x0100), 0x42)

# =====================================================================
section("3. CPU+шина: запись/чтение 128-байтового сектора (схема BIOS)")
# =====================================================================
# Образ сектора P[j] = j (0..127).
P = bytes(range(128))

# --- 3.1 WRITE: источник -> банк ---
bus, ram, qd, emu = make_harness()
load_prog(ram, 0x0100, WRITE_PROG)
for j in range(128):
    ram.write(0x3000 + j, P[j])          # источник
# Sentinel-банки и соседние области (для проверки неизменности).
qd.write_bank(0, 0x1FFF, 0xA5)           # ниже сектора
qd.write_bank(0, 0x2080, 0x5A)           # выше сектора
qd.write_bank(1, 0x1234, 0x77)           # другой банк (изоляция)
ram.write(0x2000, 0x11)                  # соседняя область основной RAM
ram.write(0x2800, 0x22)
ram.write(0x5000, 0x33)
CALLER_SP = 0x2FFF
run_program(emu, 0x0100, CALLER_SP)

# Точные байты сектора в банке 0: bank[0x2000+j] == P[j].
sector_ok = all(qd.read_bank(0, 0x2000 + j) == P[j] for j in range(128))
check("WRITE: банк 0 сектор 0x2000..0x207F == P (точные байты)", sector_ok, True)
# Выборочные проверки.
check("WRITE: bank[0x2000]==0", qd.read_bank(0, 0x2000), 0x00)
check("WRITE: bank[0x2001]==1", qd.read_bank(0, 0x2001), 0x01)
check("WRITE: bank[0x207F]==127", qd.read_bank(0, 0x207F), 127)
# Неизменность соседних областей банка.
check("WRITE: bank[0x1FFF] не изменён", qd.read_bank(0, 0x1FFF), 0xA5)
check("WRITE: bank[0x2080] не изменён", qd.read_bank(0, 0x2080), 0x5A)
check("WRITE: банк 1 изолирован (0x1234 не изменён)", qd.read_bank(1, 0x1234), 0x77)
check("WRITE: банк 1 не получил сектор (0x2000 пуст)", qd.read_bank(1, 0x2000), 0x00)
# Неизменность соседних областей основной RAM.
check("WRITE: main[0x2000] не изменён", ram.read(0x2000), 0x11)
check("WRITE: main[0x2800] не изменён", ram.read(0x2800), 0x22)
check("WRITE: main[0x5000] не изменён", ram.read(0x5000), 0x33)
# Восстановление SP.
check("WRITE: SP восстановлен", emu.sp, CALLER_SP)
# Сохранённый SP записан в основную карту (не в банк).
check("WRITE: сохранённый SP в основной карте (0x0180=0xFF)", ram.read(0x0180), 0xFF)
check("WRITE: сохранённый SP в основной карте (0x0181=0x2F)", ram.read(0x0181), 0x2F)

# --- 3.2 READ (roundtrip): тот же банк -> приёмник ---
# Загружаем READ-программу, очищаем приёмник (чтобы доказать, что READ именно
# записывает), затем выполняем. Банк уже содержит сектор после WRITE.
load_prog(ram, 0x0400, READ_PROG)
for j in range(128):
    ram.write(0x3000 + j, 0x00)
run_program(emu, 0x0400, CALLER_SP)

# Точные байты приёмника: main[0x3000+j] == P[j] (roundtrip).
dest_ok = all(ram.read(0x3000 + j) == P[j] for j in range(128))
check("READ: приёмник 0x3000..0x307F == P (roundtrip, точные байты)", dest_ok, True)
check("READ: main[0x3000]==0", ram.read(0x3000), 0x00)
check("READ: main[0x307F]==127", ram.read(0x307F), 127)
# Сектор в банке не изменён READ-ом.
check("READ: банк 0 сектор не изменён", sector_ok and all(
    qd.read_bank(0, 0x2000 + j) == P[j] for j in range(128)), True)
# Неизменность соседних областей.
check("READ: main[0x2000] не изменён", ram.read(0x2000), 0x11)
check("READ: main[0x2800] не изменён", ram.read(0x2800), 0x22)
check("READ: main[0x5000] не изменён", ram.read(0x5000), 0x33)
# Восстановление SP.
check("READ: SP восстановлен", emu.sp, CALLER_SP)
# Слот сохранения READ в основной карте.
check("READ: сохранённый SP (0x0480=0xFF)", ram.read(0x0480), 0xFF)
check("READ: сохранённый SP (0x0481=0x2F)", ram.read(0x0481), 0x2F)

# =====================================================================
section("4. CPU: обычный доступ при активном банке, XTHL, прерывание")
# =====================================================================
# --- 4.1 Обычный доступ (MOV M,A / MOV A,M / выборка инструкций) в основную карту ---
bus, ram, qd, emu = make_harness()
load_prog(ram, 0x0100, NORMAL_PROG)
qd.write_bank(0, 0x3000, 0xAA)  # sentinel в банке (не должен перезаписаться)
run_program(emu, 0x0100, 0x2FFF)
check("обычный доступ: MOV M,A записал в основную карту (main[0x3000]==0x55)",
      ram.read(0x3000), 0x55)
check("обычный доступ: MOV A,M прочитал из основной карты (A==0x55)", emu.a, 0x55)
check("обычный доступ: банк 0 NOT перезаписан (bank[0x3000]==0xAA)",
      qd.read_bank(0, 0x3000), 0xAA)

# --- 4.2 XTHL при активном банке: обмен HL со стеком (банк) ---
bus, ram, qd, emu = make_harness()
load_prog(ram, 0x0100, XTHL_PROG)
qd.write_bank(0, 0x2080, 0x11)  # предзаполнение стека банка
qd.write_bank(0, 0x2081, 0x22)
run_program(emu, 0x0100, 0x2FFF)
# После XTHL: bank[0x2080]=L=0xCD, bank[0x2081]=H=0xAB, HL=0x2211.
check("XTHL: bank[0x2080] == L (0xCD)", qd.read_bank(0, 0x2080), 0xCD)
check("XTHL: bank[0x2081] == H (0xAB)", qd.read_bank(0, 0x2081), 0xAB)
check("XTHL: HL обменян на 0x2211", (emu.h << 8) | emu.l, 0x2211)
check("XTHL: SP не изменён", emu.sp, 0x2080)

# --- 4.3 Прерывание: сохранение PC в стек (банк) ---
bus, ram, qd, emu = make_harness()
qd.set_mask(0xFE)  # банк 0
emu.interrupts_enabled = True
emu.sp = 0x2080
emu.pc = 0x1234
emu.request_interrupt(0xC7)  # RST 0
emu._handle_interrupt()
# PC сохранён в банк: bank[0x207F]=0x12 (high), bank[0x207E]=0x34 (low), SP=0x207E.
check("прерывание: bank[0x207F] == PC high (0x12)", qd.read_bank(0, 0x207F), 0x12)
check("прерывание: bank[0x207E] == PC low (0x34)", qd.read_bank(0, 0x207E), 0x34)
check("прерывание: SP уменьшен на 2", emu.sp, 0x207E)
check("прерывание: PC -> адрес RST 0 (0x00)", emu.pc, 0x00)

# =====================================================================
section("5. Профиль micro80_cpm_full: штатная загрузка с квазидиском")
# =====================================================================
try:
    from modules.system import ComputerSystem
    sys_ = ComputerSystem()
    sys_.load_profile("micro80_cpm_full")
    dev_names = list(sys_.devices.keys())
    has_qd = any("Quasi" in n or "quasi" in n.lower() for n in dev_names)
    check("профиль micro80_cpm_full загружен", sys_.profile_name, "micro80_cpm_full")
    check("профиль содержит квазидиск", has_qd, True)
    check("шина профиля: стековая маршрутизация включена",
          sys_.bus.stack_cycle_routing_enabled, True)
    # Карта: расширенная RAM + монитор ROM.
    region_names = [r.name for r in sys_.memory_regions]
    check("профиль: есть Monitor ROM", any("Monitor" in n for n in region_names), True)
except Exception as e:
    check(f"профиль micro80_cpm_full загружен (исключение: {e})", False, True)

# =====================================================================
# Итог
# =====================================================================
print("\n" + "=" * 60)
total = passed + failed
print(f"ИТОГ: {passed}/{total} тестов пройдено"
      + (f", {failed} провалено" if failed else ""))
print("=" * 60)

sys.exit(1 if failed else 0)