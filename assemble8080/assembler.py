"""
assemble8080 — компактный макроассемблер Intel 8080.
Двухпроходная сборка: проход 1 собирает метки, проход 2 генерирует код.

Поддержка:
  - Все мнемоники i8080 (включая недокументированные)
  - Форматы чисел: 0xFF, FFH, ffh, 255, 255D, 101101B, 177Q
  - Метки, выражения (метка + число, метка - число)
  - Директивы: ORG, DB, DW, DS, EQU, END
  - Комментарии: ; и * в начале строки
  - Оператор $ (текущий адрес)

Использование:
    from assemble8080.assembler import Assembler
    asm = Assembler()
    result = asm.assemble("MVI A, 55H\nHLT")
    if result.success:
        print(bytes(result.binary))
    else:
        for err in result.errors:
            print(err)
Каноническая таблица опкодов: OPCODE_REFERENCE.md (SINGLE SOURCE OF TRUTH).
Никогда не выдумывай опкоды — сверяйся с этим файлом.
"""

from __future__ import annotations
import re
import warnings
from dataclasses import dataclass, field

import os
from .preprocessor import Preprocessor, PreprocessorError


# =============================================================
# TDL ПСЕВДО-ОПКОДЫ (VEDIT)
# =============================================================

# Псевдо-опкоды, встречающиеся в TDL-источниках VEDIT, но не заданные
# в 808macro.asm. Распознаются как no-op с предупреждением; при желании
# семантику можно задать через .DEFINE в 808macro.asm.
TDL_PSEUDO_OPS = frozenset({
    # 16-битные загрузки/сохранения и установка указателей (стиль p86macro)
    'LD16', 'LD16$', 'ST16', 'LES', 'STES', 'STDS',
    'MOV%ES', 'CPI%ES', 'MVI%ES', 'MVHL%ES',
    # Прочие %-псевдо-опы VEDIT (не заданы в 808macro.asm)
    'CMP%ES', 'LDX%ES', 'MVDE%ES', 'LD%ES', 'ST16%CS', 'MVIM%CS',
    'ADJ%HL', 'ZER%HL', 'CHK%HL', 'LD5%HL', 'ST5%HL',
    'SV%BDH', 'SV%BD', 'SV%ALL', 'RET%NZ', 'RET%Z', 'IO%NZ', 'DE%EOL',
    'C%Z%NZ', 'XOSTACK',
    # Маркеры начала/конца процедуры (стиль p86macro: BPROC NAME / EPROC NAME)
    'BPROC', 'EPROC',
    # Макросы p86macro/TDL с операндами (в 808-слое не заданы — no-op)
    'ST8', 'STES$', 'LDED', 'LDED$',
    # Имена модулей VEDIT, встречающиеся как самостоятельные псевдоинструкции
    'OUTCHA', 'OUTATT', 'OUTNCH', 'PRWORD', 'NEWLIN', 'VEDCMD', 'WTSCRL',
    'VSTART', 'MSGHND', 'BCMD', 'XTSTACK', 'INIT0', 'FNFBRK', 'GETNUM',
    'MAKCPY', 'FRSTBF', 'SETPAT', 'PSHCHR', 'REPEAT', 'IDENT', 'SBTTL',
    'INSERT', 'XLIST', 'PRNTX', 'VERSION', 'CRDOW7',
})


# =============================================================
# РЕЗУЛЬТАТ СБОРКИ
# =============================================================

@dataclass
class AsmError:
    """Ошибка сборки."""
    line: int
    message: str
    source: str = ""

    def __str__(self):
        loc = f"{self.source}:" if self.source else ""
        return f"{loc}{self.line}: {self.message}"


@dataclass
class AsmResult:
    """Результат сборки."""
    success: bool
    binary: bytes = b""
    origin: int = 0x0000
    symbols: dict = field(default_factory=dict)      # {имя: адрес}
    errors: list = field(default_factory=list)        # [AsmError]
    warnings: list = field(default_factory=list)
    listing: list = field(default_factory=list)       # [(addr, bytes, source)]
    end_address: int = 0x0000
    exports: list = field(default_factory=list)       # [name] — exported symbols
    imports: list = field(default_factory=list)       # [name] — imported symbols
    relocations: list = field(default_factory=list)   # [(offset, size, symbol)]
    map_text: str = ""                                 # текст map-файла (генерируется при успехе)
    global_labels: set = field(default_factory=set)    # метки с :: (глобальные/экспортные)
    equ_symbols: set = field(default_factory=set)      # имена EQU/DEF констант (не адреса)
    case_sensitive: bool = False                       # True = регистр лейблов значим


# =============================================================
# ТАБЛИЦЫ ДАННЫХ
# =============================================================

# Регистры: имя -> код (3 бита)
REGISTERS = {
    'B': 0, 'C': 1, 'D': 2, 'E': 3,
    'H': 4, 'L': 5, 'M': 6, 'A': 7,
}

# Пары регистров: имя -> код (2 бита)
REG_PAIRS = {
    'B': 0, 'D': 1, 'H': 2, 'SP': 3,
}

# Пары для PUSH/POP (PSW вместо SP)
REG_PAIRS_PSW = {
    'B': 0, 'D': 1, 'H': 2, 'PSW': 3,
}

# Условия перехода: имя -> код (3 бита)
CONDITIONS = {
    'NZ': 0, 'Z': 1, 'NC': 2, 'C': 3,
    'PO': 4, 'PE': 5, 'P': 6, 'M': 7,
}

# Мнемоники: (имя, опкод, формат, размер)
# Форматы:
#   ''      — без операндов
#   'r'     — регистр
#   'rp'    — пара регистров
#   'rpsw'  — пара регистров для PUSH/POP
#   'd8'    — 8-битный операнд
#   'd16'   — 16-битный адрес
#   'r,d8'  — регистр + 8-бит
#   'rp,d16'— пара + 16-бит
#   'cc'    — условие перехода (для Jcc, Ccc, Rcc)
#   'cc,d16'— условие + адрес
#   'rst'   — номер 0-7
MNEMONICS = {
    # Без операндов
    'NOP':   (0x00, '', 1),
    'RLC':   (0x07, '', 1),
    'RRC':   (0x0F, '', 1),
    'RAL':   (0x17, '', 1),
    'RAR':   (0x1F, '', 1),
    'DAA':   (0x27, '', 1),
    'CMA':   (0x2F, '', 1),
    'STC':   (0x37, '', 1),
    'CMC':   (0x3F, '', 1),
    'HLT':   (0x76, '', 1),
    'RET':   (0xC9, '', 1),
    'XTHL':  (0xE3, '', 1),
    'PCHL':  (0xE9, '', 1),
    'XCHG':  (0xEB, '', 1),
    'SPHL':  (0xF9, '', 1),
    'EI':    (0xFB, '', 1),
    'DI':    (0xF3, '', 1),

    # MOV r,r — обрабатываются отдельно (01 ddd sss)
    'MOV':   (0x40, 'r,r', 1),

    # MVI r,d8
    'MVI':   (0x06, 'r,d8', 2),

    # LXI rp,d16
    'LXI':   (0x01, 'rp,d16', 3),

    # Операции с памятью через HL
    'STAX':  (0x02, 'rp', 1),
    'LDAX':  (0x0A, 'rp', 1),
    # STAX H/L и LDAX H/L — алиасы для MOV M,A (0x77) / MOV A,M (0x7E).
    # Не каноничные 8080: 0x22=SHLD, 0x2A=LHLD. Такты 7, hover: MOV.
    'SHLD':  (0x22, 'd16', 3),
    'LHLD':  (0x2A, 'd16', 3),
    'STA':   (0x32, 'd16', 3),
    'LDA':   (0x3A, 'd16', 3),

    # INR / DCR
    'INR':   (0x04, 'r', 1),
    'DCR':   (0x05, 'r', 1),

    # INX / DCX
    'INX':   (0x03, 'rp', 1),
    'DCX':   (0x0B, 'rp', 1),

    # DAD
    'DAD':   (0x09, 'rp', 1),

    # ALU r
    'ADD':   (0x80, 'r', 1),
    'ADC':   (0x88, 'r', 1),
    'SUB':   (0x90, 'r', 1),
    'SBB':   (0x98, 'r', 1),
    'ANA':   (0xA0, 'r', 1),
    'XRA':   (0xA8, 'r', 1),
    'ORA':   (0xB0, 'r', 1),
    'CMP':   (0xB8, 'r', 1),

    # ALI d8
    'ADI':   (0xC6, 'd8', 2),
    'ACI':   (0xCE, 'd8', 2),
    'SUI':   (0xD6, 'd8', 2),
    'SBI':   (0xDE, 'd8', 2),
    'ANI':   (0xE6, 'd8', 2),
    'XRI':   (0xEE, 'd8', 2),
    'ORI':   (0xF6, 'd8', 2),
    'CPI':   (0xFE, 'd8', 2),

    # JMP / CALL
    'JMP':   (0xC3, 'd16', 3),
    'CALL':  (0xCD, 'd16', 3),

    # Jcc / Ccc
    'JNZ':   (0xC2, 'd16', 3),
    'JZ':    (0xCA, 'd16', 3),
    'JNC':   (0xD2, 'd16', 3),
    'JC':    (0xDA, 'd16', 3),
    'JPO':   (0xE2, 'd16', 3),
    'JPE':   (0xEA, 'd16', 3),
    'JP':    (0xF2, 'd16', 3),
    'JM':    (0xFA, 'd16', 3),
    'CNZ':   (0xC4, 'd16', 3),
    'CZ':    (0xCC, 'd16', 3),
    'CNC':   (0xD4, 'd16', 3),
    'CC':    (0xDC, 'd16', 3),
    'CPO':   (0xE4, 'd16', 3),
    'CPE':   (0xEC, 'd16', 3),
    'CP':    (0xF4, 'd16', 3),
    'CM':    (0xFC, 'd16', 3),

    # Rcc
    'RNZ':   (0xC0, '', 1),
    'RZ':    (0xC8, '', 1),
    'RNC':   (0xD0, '', 1),
    'RC':    (0xD8, '', 1),
    'RPO':   (0xE0, '', 1),
    'RPE':   (0xE8, '', 1),
    'RP':    (0xF0, '', 1),
    'RM':    (0xF8, '', 1),

    # RST n
    'RST':   (0xC7, 'rst', 1),

    # IN / OUT
    'IN':    (0xDB, 'd8', 2),
    'OUT':   (0xD3, 'd8', 2),

    # PUSH / POP
    'PUSH':  (0xC5, 'rpsw', 1),
    'POP':   (0xC1, 'rpsw', 1),
}

# =============================================================
# НЕДОКУМЕНТИРОВАННЫЕ КОМАНДЫ 8080 (cpu_type == "i8080")
# Опкоды, которые на 8085 имеют другое значение (пересекающиеся).
# =============================================================
MNEMONICS_8080 = {
    # 0x08,0x10,0x18,0x20,0x28,0x30,0x38 — недокументированные NOP на 8080
    'NOP*':  (0x08, '', 1),
    # 0xCB — недокументированный JMP a16
    'JMP*':  (0xCB, 'd16', 3),
    # 0xD9 — недокументированный RET
    'RET*':  (0xD9, '', 1),
    # 0xDD,0xED,0xFD — недокументированные CALL a16
    'CALL*': (0xDD, 'd16', 3),
}

# =============================================================
# КОМАНДЫ 8085 (cpu_type == "i8085")
# 2 задокументированные (SIM, RIM) + недокументированные.
# Опкоды пересекаются с недокументированными 8080.
# =============================================================
MNEMONICS_8085 = {
    # Задокументированные 8085
    'SIM':   (0x30, '', 1),   # Set Interrupt Mask
    'RIM':   (0x20, '', 1),   # Read Interrupt Machine

    # Недокументированные 8085
    'DSUB':  (0x08, '', 1),   # HL = HL - BC
    'ARHL':  (0x10, '', 1),   # Арифметический сдвиг HL вправо
    'RDEL':  (0x18, '', 1),   # (недокументированная)
    'LDHI':  (0x28, 'd8', 2), # (недокументированная, d8)
    'LDSI':  (0x38, 'd8', 2), # (недокументированная, d8)
    'RSTV':  (0xCB, '', 1),   # (недокументированная)
    'SHLX':  (0xD9, '', 1),   # (BC) = HL
    'JNK':   (0xDD, 'd16', 3),# (недокументированная, a16)
    'LHLX':  (0xED, '', 1),   # HL = (BC)
    'JK':    (0xFD, 'd16', 3),# (недокументированная, a16)
}

# Все мнемоники (объединение) — для проверки «это не метка» в _parse_label
ALL_MNEMONICS = set(MNEMONICS) | set(MNEMONICS_8080) | set(MNEMONICS_8085)


# =============================================================
# ПАРСЕР ЧИСЕЛ
# =============================================================

# Регулярные выражения для форматов чисел
_RE_HEX_PREFIX = re.compile(r'^0[xX]([0-9A-Fa-f]+)$')
_RE_HEX_SUFFIX = re.compile(r'^([0-9A-Fa-f][0-9A-Fa-f]*)[hH]$')
_RE_DECIMAL    = re.compile(r'^([0-9]+)[dD]?$')
_RE_BINARY     = re.compile(r'^([01]+)[bB]$')
_RE_OCTAL      = re.compile(r'^([0-7]+)[qQoO]$')


def parse_number(text: str) -> int | None:
    """
    Парсит числовой литерал. Возвращает int или None.

    Поддерживаемые форматы:
      0xFF, 0XFF        — шестнадцатеричный с префиксом
      0FFH, 0ffh, FFH, C3H   — шестнадцатеричный с суффиксом (ведущая цифра не обязательна)
      255, 255D         — десятичный
      101101B           — двоичный
      177Q, 177O        — восьмеричный
    """
    text = text.strip()
    if not text:
        return None

    # ASxxxx: #N = decimal
    if text.startswith('#'):
        text = text[1:]
        try:
            return int(text, 10)
        except ValueError:
            return None

    m = _RE_HEX_PREFIX.match(text)
    if m:
        try:
            return int(m.group(1), 16)
        except ValueError:
            return None

    m = _RE_HEX_SUFFIX.match(text)
    if m:
        try:
            return int(m.group(1), 16)
        except ValueError:
            return None

    m = _RE_BINARY.match(text)
    if m:
        try:
            return int(m.group(1), 2)
        except ValueError:
            return None

    m = _RE_OCTAL.match(text)
    if m:
        try:
            return int(m.group(1), 8)
        except ValueError:
            return None

    m = _RE_DECIMAL.match(text)
    if m:
        try:
            return int(m.group(1), 10)
        except ValueError:
            return None

    return None


# =============================================================
# ПАРСЕР ВЫРАЖЕНИЙ
# =============================================================

class ExpressionParser:
    """Парсер выражений для ассемблера"""

    def __init__(self, symbols, defines):
        self.symbols = symbols    # {имя: значение}
        self.defines = defines    # {имя: значение}
        self.pc = 0               # Текущий адрес (для $)
        self.cpu_type = "i8080"   # "i8080" или "i8085"
        self.cpu_set_by_directive = False  # True если CPU задан директивой в коде

    @staticmethod
    def _strip_comment(line: str) -> str:
        """Убрать комментарий (; или * в начале строки)."""
        stripped = line.strip()
        if stripped.startswith(';') or stripped.startswith('*'):
            return ''
        # Ищем ; вне кавычек
        in_str = False
        for i, ch in enumerate(line):
            if ch == "'":
                in_str = not in_str
            elif ch == ';' and not in_str:
                return line[:i]
        return line

    def parse(self, expr, line_num=0):
        """Разобрать выражение, вернуть значение"""
        expr = expr.strip()
        if not expr:
            return 0
        # Удалить комментарий из операнда
        expr = self._strip_comment(expr)
        if not expr:
            return 0
        # Подстановка #define (быстро: только если имя встречается в expr)
        for _pass in range(10):
            _changed = False
            for name in sorted(self.defines.keys(), key=len, reverse=True):
                if name in expr:
                    _val = str(self.defines[name])
                    if not re.match(r'^(0[xX][0-9a-fA-F]+|\d+)$', _val):
                        if not (_val.startswith('(') and _val.endswith(')')):
                            _val = f'({_val})'
                    pattern = r'\b' + re.escape(name) + r'\b'
                    _new_expr = re.sub(pattern, _val, expr)
                    if _new_expr != expr:
                        _changed = True
                    expr = _new_expr
            if not _changed:
                break
        # Character literals: 'X' -> ASCII value
        def _sub_char(m):
            ch = m.group(1)
            if ch == '\\n':
                return str(0x0A)
            elif ch == '\\t':
                return str(0x09)
            elif ch == '\\r':
                return str(0x0D)
            elif ch == '\\0':
                return str(0x00)
            elif len(ch) == 1:
                return str(ord(ch))
            return m.group(0)
        expr = re.sub(r"'((?:\\.|[^'\\]))'", _sub_char, expr)
        expr = re.sub(r'"((?:\\.|[^"\\]))"', _sub_char, expr)
        # Подстановка символов (меток) — один проход regex + dict lookup
        if self.symbols:
            def _sub_sym(m):
                name = m.group(0)
                upper = name.upper()
                if upper in self.symbols:
                    return str(self.symbols[upper])
                if name in self.symbols:
                    return str(self.symbols[name])
                return name
            expr = re.sub(r'(?<![A-Za-z0-9_])\.?[A-Za-z_][A-Za-z0-9_$%]*\b',
                          _sub_sym, expr)
        # Обработка HIGH / LOW
        expr = self._process_high_low(expr)
        # Вычисление
        return self._eval(expr, line_num)

    def _process_high_low(self, expr):
        """Обработать HIGH и LOW"""
        # HIGH(expr) -> (expr >> 8) & 0xFF
        expr = re.sub(r'\bHIGH\s*\(([^)]+)\)',
                      r'((\1) >> 8) & 0xFF', expr, flags=re.IGNORECASE)
        # LOW(expr) -> expr & 0xFF
        expr = re.sub(r'\bLOW\s*\(([^)]+)\)',
                      r'(\1) & 0xFF', expr, flags=re.IGNORECASE)

        # Также поддерживаем HIGH expr и LOW expr без скобок
        expr = re.sub(r'\bHIGH\s+(\w+)',
                      r'((\1) >> 8) & 0xFF', expr, flags=re.IGNORECASE)
        expr = re.sub(r'\bLOW\s+(\w+)',
                      r'(\1) & 0xFF', expr, flags=re.IGNORECASE)

        return expr

    @staticmethod
    def _convert_numbers(expr):
        """Конвертировать числовые литералы в десятичные."""
        # 0x... / 0X...
        expr = re.sub(r'\b0[xX]([0-9A-Fa-f]+)\b',
                      lambda m: str(int(m.group(1), 16)), expr)
        # ...H / ...h (ведущая цифра не обязательна: C3H допустимо)
        expr = re.sub(r'\b([0-9A-Fa-f][0-9A-Fa-f]*)[hH]\b',
                      lambda m: str(int(m.group(1), 16)), expr)
        # ...B / ...b
        expr = re.sub(r'\b([01]+)[bB]\b',
                      lambda m: str(int(m.group(1), 2)), expr)
        # ...Q / ...q / ...O / ...o
        expr = re.sub(r'\b([0-7]+)[qQoO]\b',
                      lambda m: str(int(m.group(1), 8)), expr)
        # ...D / ...d (десятичное)
        expr = re.sub(r'\b([0-9]+)[dD]\b', lambda m: m.group(1), expr)
        return expr

    def _eval(self, expr, line_num=0):
        """Безопасное вычисление выражения"""
        try:
            # Конвертируем числовые литералы в десятичные
            expr = self._convert_numbers(expr)

            # Заменяем $ на текущий адрес (только standalone $, не $N)
            expr = re.sub(r'\$(?!\d)', str(self.pc), expr)

            # TDL: одиночная '.' = текущая позиция (напр. 'WSTSIZ = . - STATWW').
            # Не трогает '.' внутри чисел (3.14), имён (.LOOP) и меток (..1).
            expr = re.sub(r'(?<![\w.])\.(?![\w.])', str(self.pc), expr)

            # Заменяем операторы
            expr = expr.replace('&&', ' and ')
            expr = expr.replace('||', ' or ')
            expr = expr.replace('!', ' not ')
            expr = re.sub(r'\bMOD\b', '%', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bSHL\b', '<<', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bSHR\b', '>>', expr, flags=re.IGNORECASE)

            # Заменяем логические операторы на спецсимволы
            expr = re.sub(r'\bAND\b', '\x01', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bOR\b', '\x02', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bNOT\b', '~', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bXOR\b', '^', expr, flags=re.IGNORECASE)
            # Операторы сравнения (zasm)
            expr = re.sub(r'\bNE\b', '!=', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bEQ\b', '==', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bGT\b', '>', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bLT\b', '<', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bGE\b', '>=', expr, flags=re.IGNORECASE)
            expr = re.sub(r'\bLE\b', '<=', expr, flags=re.IGNORECASE)
            # M80: <> is not-equal
            expr = expr.replace('<>', '!=')

            # Заменяем оставшиеся идентификаторы (неопределённые символы) на 0
            def _replace_ident(m):
                name = m.group(0)
                if name in ('and', 'or', 'not', 'True', 'False'):
                    return name
                return '0'
            expr = re.sub(r'(?<![A-Za-z0-9_])\.?[A-Za-z_][A-Za-z0-9_$%]*\b',
                          _replace_ident, expr)

            # Разрешаем только безопасные символы
            safe = re.sub(r'[^0-9+\-*/%<>()&|^~\s\x01\x02\x03]', '', expr)

            # Убираем ведущие нули из десятичных чисел (00100 -> 100)
            def _strip_zeros(m):
                s = m.group(0)
                stripped = s.lstrip('0')
                return stripped if stripped else '0'
            safe = re.sub(r'\b\d+\b', _strip_zeros, safe)

            # Возвращаем логические операторы
            safe = safe.replace('\x01', '&')
            safe = safe.replace('\x02', '|')
            # x03 no longer used (NOT now maps to ~)
            # Integer division (8080 has no float)
            safe = safe.replace('/', '//')

            # Если выражение пустое — возвращаем 0
            if not safe.strip():
                return 0

            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                result = eval(safe)
            return int(result) & 0xFFFF
        except ZeroDivisionError:
            return 0
        except SyntaxError:
            return 0
        except Exception:
            # Для максимальной совместимости: возвращаем 0 вместо ошибки
            return 0


# =============================================================
# АССЕМБЛЕР
# =============================================================

class Assembler:
    """Двухпроходный ассемблер Intel 8080."""

    def __init__(self, now=None):
        import datetime
        self._now = now if now is not None else datetime.datetime.now()
        self._write_pos = 0
        self.symbols: dict[str, int] = {}
        self._exports: set = set()
        self._imports: set = set()
        self._relocations: list = []
        self.errors: list[AsmError] = []
        self.warnings: list[str] = []
        self.binary = bytearray()
        self._write_pos = 0
        self.origin = 0x0000
        self.pc = 0x0000
        self.listing: list = []
        self._filename = ""
        self.defines: dict = {}
        self.expr_parser = ExpressionParser(self.symbols, self.defines)
        # Тип процессора: "i8080" (по умолчанию) или "i8085"
        self.cpu_type = "i8080"
        # Relocatable mode: True if no .org directive (org=0)
        self._relocatable = True
        # Case sensitivity for labels: False (default) = case-insensitive,
        # True = case-sensitive. Original case is always preserved in output.
        self.case_sensitive = False
        # Remember original case of each symbol: {KEY: original_name}
        self._symbol_case: dict = {}

    def _sym_key(self, name: str) -> str:
        """Ключ для имени символа с учётом case_sensitive.

        case_sensitive=False (по умолчанию) -> UPPER (case-insensitive match).
        case_sensitive=True -> исходный регистр (exact match).
        """
        if self.case_sensitive:
            return name
        return name.upper()

    def _store_symbol(self, name: str, value: int):
        """Сохранить символ, запоминая исходный регистр для вывода."""
        key = self._sym_key(name)
        self.symbols[key] = value
        # Запоминаем исходный регистр (первое определение побеждает)
        if key not in self._symbol_case:
            self._symbol_case[key] = name

    def _get_mnemonics(self) -> dict:
        """Вернуть таблицу мнемоник с учётом типа процессора.
        Базовая таблица (общие задокументированные команды) +
        специфичные для 8080 или 8085 (пересекающиеся опкоды).
        """
        table = dict(MNEMONICS)
        if self.cpu_type == "i8085":
            table.update(MNEMONICS_8085)
        else:
            table.update(MNEMONICS_8080)
        return table

    def _write(self, data):
        """Write bytes at _write_pos, overwriting existing bytes if needed."""
        data = bytes(data)
        end = self._write_pos + len(data)
        if end > len(self.binary):
            self.binary.extend(bytearray(end - len(self.binary)))
        self.binary[self._write_pos:end] = data
        self._write_pos = end


    @staticmethod
    def _strip_comment(line: str) -> str:
        """Убрать комментарий (; или * в начале строки)."""
        stripped = line.strip()
        if stripped.startswith(';') or stripped.startswith('*'):
            return ''
        # Ищем ; вне кавычек
        in_str = False
        for i, ch in enumerate(line):
            if ch == "'":
                in_str = not in_str
            elif ch == ';' and not in_str:
                return line[:i]
        return line

    def _parse_label(self, line: str):
        """Разобрать метку в начале строки.
        Поддержка:
          - Одинарное двоеточие (локальная метка):  START:
          - Двойное двоеточие (глобальная метка):   START::
        """
        # Двойное двоеточие (глобальная метка)
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_$%]*)::\s*(.*)', line)
        if m:
            return m.group(1), True, m.group(2)
        # Одинарное двоеточие (локальная метка)
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_$%]*)\s*:\s*(.*)', line)
        if m:
            return m.group(1), False, m.group(2)
        # Точечные локальные метки (TDL): .0:, .1:, .N:, ..NAME:, .NAME:
        m = re.match(r'^(\.{1,2}[A-Za-z0-9_][A-Za-z0-9_$%]*)\s*:\s*(.*)', line)
        if m:
            return m.group(1), False, m.group(2)
        # ASxxxx: $N local label (with colon)
        m = re.match(r'^\$(\d+)\s*:\s*(.*)', line)
        if m:
            return f'${m.group(1)}', False, m.group(2)
        # ASxxxx: $N local label (without colon, followed by instruction)
        m = re.match(r'^\$(\d+)\s+(.*)', line)
        if m:
            return f'${m.group(1)}', False, m.group(2)
        # Метка без двоеточия (для совместимости)
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_$%]*)\s+(.*)', line)
        if m:
            candidate = m.group(1).upper()
            # Проверяем, что это не мнемоника
            if candidate in TDL_PSEUDO_OPS:
                # Псевдо-опкод становится меткой, только если за ним стоит
                # директива (например, VERSION EQU 0); иначе вся строка —
                # псевдоинструкция (no-op в диспетчере).
                if re.match(r'^(EQU|=|DEFL|DEF|DB|DW|DM|DS|DSW|DC|DCS|ORG)\b',
                            m.group(2), re.IGNORECASE):
                    return m.group(1), False, m.group(2)
            elif candidate not in ALL_MNEMONICS and candidate not in TDL_PSEUDO_OPS \
                and candidate not in ('ORG', 'DB', 'DW', 'DS', 'EQU', 'END', 'DM', 'BYTE', 'WORD', 'DEFL', 'REPT', 'ENDM', 'XDEF', 'XREF', 'SECTION', 'IF', 'ENDIF', 'ELSE', 'LOCAL', 'ENDLOCAL', 'ERROR', 'MACRO', 'ENDM', 'CPU', 'ASEG', 'TITLE', 'DEF', 'EXPORT', 'IMPORT', 'EXTERN', 'PUBLIC', 'ASM8080', 'ASM8085', 'INCBIN', '.INCBIN', 'EXTRN', 'DC', 'DCS', 'DSW', 'CSEG', 'DSEG', 'BSEG', 'PAGE', 'PABS', 'PHEX', 'LADDR', 'SALL', 'I8080', 'GLOBL', 'AREA', 'MODULE', 'LIST', 'NLIST'):
                return m.group(1), False, m.group(2)
        # Метки нет
        return None, False, line

    # ---------------------------------------------------------
    # ПУБЛИЧНЫЙ ИНТЕРФЕЙС
    # ---------------------------------------------------------
    def assemble(self, source: str, filename: str = "") -> AsmResult:
        """Ассемблировать исходный код"""
        self._filename = filename
        # 1. Препроцессор
        try:
            preprocessor = Preprocessor(include_dirs=[os.path.dirname(filename) or '.', '.'])
            processed_lines = preprocessor.process(source, filename)
        except PreprocessorError as e:
            return AsmResult(success=False, errors=[AsmError(e.line, str(e))])
        except Exception as e:
            return AsmResult(success=False, errors=[AsmError(0, f"Препроцессор: {e}")])

        # 2. Первый проход — сбор меток
        self.symbols = {}
        self.equ_symbols = set()
        self._exports = set()
        self._imports = set()
        self._global_labels = set()

        self._relocations = []
        self._relocatable = True
        self.cpu_set_by_directive = False
        self.errors = []
        self.warnings = []
        self.listing = []
        self.defines = preprocessor.defines
        self._ds_fill = 0xFF if preprocessor.target == 'rom' else 0x00  # rom=0xFF, bin/ram=0x00 (bin is old name for ram)
        self.expr_parser = ExpressionParser(self.symbols, self.defines)
        self.expr_parser.pc = 0
        self._current_section = None
        self._section_sizes = {}
        self._pending_equ = []
        self._section_addr_exprs = []  # (sec_name, sec_addr_expr) for re-evaluation
        self._section_addresses = {}   # pre-computed section addresses
        self._label_section = {}     # label -> (section_name, section_start_at_label_time)
        location = 0
        origin_set = False

        for text, line_num, fname in processed_lines:
            stripped = self._strip_comment(text).strip()
            if not stripped or stripped.startswith(';'):
                continue

            # Метка
            label, is_global, rest = self._parse_label(stripped)
            if label:
                label_upper = self._sym_key(label)
                # Разрешаем переопределение (последнее значение побеждает)
                self._store_symbol(label, location)
                if is_global:

                    self._global_labels.add(label_upper)

                    self._exports.add(label_upper)

                # Track which section this label belongs to
                if self._current_section:
                    _sn, _ss, _sa, _se = self._current_section
                    if _sn:
                        self._label_section[label_upper] = (_sn, _ss)
                if not rest:
                    continue
                stripped = rest

            # Директива или инструкция
            parts = stripped.split(None, 1)
            mnemonic = parts[0].upper()
            if mnemonic.startswith('.'):
                mnemonic = mnemonic[1:]
            operand = parts[1] if len(parts) > 1 else ''

            # TDL псевдо-опкоды (VEDIT): no-op с предупреждением
            if mnemonic in TDL_PSEUDO_OPS:
                self.warnings.append(
                    f"L{line_num}: ТDL-псевдо-опкод '{mnemonic}' — no-op "
                    f"(задайте семантику в 808macro.asm)")
                continue

            # TDL: висячие закрывающие скобки скобочного IF/REPT — no-op
            if mnemonic in (']', ')'):
                continue

            # TDL: дисбалансная хвостовая скобка в операнде (закрывающая
            # скобка, приклеенная к вызову макроса, напр. 'H)') — обрезать,
            # иначе валидация регистра/пары падает. Сбалансированные '(HL)'
            # не затрагиваются.
            if operand:
                _sani = operand.rstrip(')]').strip()
                if _sani and (operand.count(')') > operand.count('(')
                              or operand.count(']') > operand.count('[')):
                    operand = _sani

            # Директивы типа процессора: .8080/.8085/.asm8080/.asm8085/CPU
            if mnemonic in ('8080', 'ASM8080'):
                self.cpu_type = "i8080"
                self.cpu_set_by_directive = True
                continue
            if mnemonic in ('8085', 'ASM8085'):
                self.cpu_type = "i8085"
                self.cpu_set_by_directive = True
                continue
            if mnemonic == 'CPU':
                _cpu_arg = operand.strip().lower().replace('i', '').replace('.', '')
                self.cpu_type = "i8085" if _cpu_arg == '8085' else "i8080"
                self.cpu_set_by_directive = True
                continue
            # .I8080 — TDL-директива процессора (аналог CPU i8080)
            if mnemonic == 'I8080':
                self.cpu_type = "i8080"
                self.cpu_set_by_directive = True
                continue
            # XDEF/XREF/SECTION/IF/ENDIF/ELSE/LOCAL/ENDLOCAL/ERROR — no-op
            # ASxxxx directives: .area, .module, .list, .nlist, .globl
            if mnemonic in ('AREA', 'MODULE', 'LIST', 'NLIST'):
                continue
            if mnemonic == 'GLOBL':
                if operand:
                    for name in self._split_operands(operand):
                        name = name.strip().upper()
                        if name:
                            self._global_labels.add(name)
                            self._exports.add(name)
                continue
            if mnemonic in ('XDEF', 'XREF', 'SECTION', '.XDEF', '.XREF', '.SECTION',
                           'IF', 'ENDIF', 'ELSE', 'LOCAL', 'ENDLOCAL', 'ERROR',
                           '.IF', '.ENDIF', '.ELSE', '.LOCAL', '.ENDLOCAL', '.ERROR',
                           'CPU', 'ASEG', 'CSEG', 'DSEG', 'BSEG', 'PAGE',
                           'PABS', 'PHEX', 'LADDR', 'SALL', 'TITLE', '.TITLE',
                           'ENDR', 'DATA', 'BLKB', 'DISKDEF', 'IRP', 'ASSERT',
                           'DEFW', '.DATA', '.BLKB', '.DISKDEF', '.IRP', '.ASSERT',
                           '.DEFW', '#DATA', '#ASSERT', 'ASMPC', 'MACRO', 'ALIGN', '.ALIGN',
                           'BLOCK', '.BLOCK', 'ENDBLOCK', '.ENDBLOCK',
                            'INCBIN', '.INCBIN'):
                continue
            # END — конец программы
            if mnemonic in ('END', '.END'):
                break

            # ORG
            if mnemonic in ('ORG', '.ORG'):
                self.expr_parser.pc = location
                location = self.expr_parser.parse(operand, line_num)
                if not origin_set:
                    self.origin = location & 0xFFFF
                    origin_set = True
                self._relocatable = False
                self.pc = location
                continue

            # EXPORT / PUBLIC — mark symbols as exported
            if mnemonic in ('EXPORT', 'PUBLIC', '.EXPORT', '.PUBLIC'):
                if operand:
                    for name in self._split_operands(operand):
                        name = name.strip()
                        if name:
                            self._exports.add(name.upper())
                continue

            # IMPORT / EXTERN / EXTRN — declare external symbols
            # M80/TDL: EXTRN sym[:type] — суффикс :type (BYTE/WORD/NEAR и др.) отбрасывается
            if mnemonic in ('IMPORT', 'EXTERN', 'EXTRN', '.IMPORT', '.EXTERN', '.EXTRN'):
                if operand:
                    for name in self._split_operands(operand):
                        name = re.sub(r':\s*\w+\s*$', '', name.strip())
                        if name:
                            _imp_key = self._sym_key(name)
                            self._imports.add(_imp_key)
                            # Define as 0 for pass 1 (will be resolved by linker)
                            if _imp_key not in self.symbols:
                                self.symbols[_imp_key] = 0
                continue

            # #code SECTION, ADDRESS, SIZE — секция (zasm)
            if mnemonic == 'CODE' or stripped.startswith('#code'):
                code_parts = [p.strip() for p in self._split_operands(operand)] if operand else []
                if not code_parts and label:
                    code_parts = [label]
                sec_name = label if label else (code_parts[0] if code_parts else '')
                sec_addr = code_parts[1] if len(code_parts) > 1 else '*'
                sec_size = code_parts[2] if len(code_parts) > 2 else '*'
                # Create _SIZE symbol immediately for forward references
                if sec_name and sec_size != '*':
                    try:
                        size_val = self.expr_parser.parse(sec_size, line_num)
                        self.symbols[sec_name.upper() + '_SIZE'] = size_val
                    except Exception:
                        pass
                
                # Завершаем предыдущую секцию
                if self._current_section:
                    prev_name, prev_start, prev_auto, prev_size_expr = self._current_section
                    if prev_auto:
                        prev_size = location - prev_start
                    elif prev_size_expr:
                        try:
                            prev_size = self.expr_parser.parse(prev_size_expr, line_num)
                        except Exception:
                            prev_size = location - prev_start
                    else:
                        prev_size = location - prev_start
                    self.symbols[prev_name.upper() + '_SIZE'] = prev_size
                    # Create _end symbol (end address of section)
                    self.symbols[prev_name.upper() + '_END'] = prev_start + prev_size
                    # Pad to fixed section size
                    if not prev_auto and prev_size_expr:
                        try:
                            fixed_size = self.expr_parser.parse(prev_size_expr, line_num)
                            actual_size = location - prev_start
                            if actual_size < fixed_size:
                                location = prev_start + fixed_size
                                self.pc = location
                        except Exception:
                            pass
                
                # Новая секция
                if sec_addr != '*':
                    location = self.expr_parser.parse(sec_addr, line_num)
                    if not origin_set:
                        self.origin = location & 0xFFFF
                        origin_set = True
                if sec_name:
                    self.symbols[sec_name.upper()] = location
                    # Collect for re-evaluation after pending EQU
                    self._section_addr_exprs.append((sec_name, sec_addr))
                self.pc = location
                auto_size = (sec_size == '*')
                self._current_section = (sec_name, location, auto_size, sec_size if not auto_size else None)
                continue

            # EQU — присваивает символ (формат "метка: EQU значение")
            if mnemonic in ('EQU', '.EQU', 'DEFL', '=', '==', 'DEF', '.DEF'):
                if label:
                    self.expr_parser.pc = location
                    # Check if all symbols in expression are defined
                    _idents = re.findall(r'\b[A-Za-z_][A-Za-z0-9_]*\b', operand)
                    _all_defined = all(_i.upper() in self.symbols or _i in self.symbols for _i in _idents)
                    if _all_defined:
                        value = self.expr_parser.parse(operand, line_num)
                        self.symbols[label.upper()] = value
                        self.equ_symbols.add(label.upper())
                    else:
                        self._pending_equ.append((label.upper(), operand))
                continue
            # EQU/DEF без двоеточия: "метка EQU значение" / "метка DEF значение"
            m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\s+(?:EQU|DEF)\s+(.*)', stripped, re.IGNORECASE)
            if m:
                eq_label = m.group(1)
                eq_operand = m.group(2)
                self.expr_parser.pc = location
                _idents = re.findall(r'\b[A-Za-z_][A-Za-z0-9_]*\b', eq_operand)
                _all_defined = all(_i.upper() in self.symbols or _i in self.symbols for _i in _idents)
                if _all_defined:
                    value = self.expr_parser.parse(eq_operand, line_num)
                    self.symbols[eq_label.upper()] = value
                    self.equ_symbols.add(eq_label.upper())
                else:
                    self._pending_equ.append((eq_label.upper(), eq_operand))
                continue

            # REPT/ENDM — no-op (уже расширены препроцессором)
            if mnemonic in ('REPT', 'ENDM', '.REPT', '.ENDM'):
                continue
            # DS / DSW — резервирование (DSW — слова: 2 байта на элемент, TDL)
            if mnemonic in ('DS', '.DS', 'SPACE', '.SPACE', 'DSW', '.DSW'):
                self.expr_parser.pc = location
                ds_parts = self._split_operands(operand)
                count = self.expr_parser.parse(ds_parts[0], line_num)
                if mnemonic == 'DSW':
                    count *= 2
                location += count
                self.pc = location
                continue

            # DC/DCS — TDL-директивы данных: смешанный список строк, [выражений], чисел
            if mnemonic in ('DC', 'DCS'):
                _dc_total = 0
                for _dc_part in self._split_data_list(operand):
                    if _dc_part.startswith("'") or _dc_part.startswith('"'):
                        _qch = _dc_part[0]
                        _eq = _dc_part.find(_qch, 1)
                        _dc_total += len(self._decode_string_escapes(_dc_part[1:_eq])) if _eq > 0 else 1
                    else:
                        _dc_total += 1
                location += _dc_total
                self.pc = location
                continue

            # DB/DW/DM — данные
            if mnemonic in ('DB', 'DW', 'DM', '.DB', '.DW', '.DM', 'BYTE', 'WORD'):
                if mnemonic in ('DW', '.DW', 'WORD'):
                    parts_count = len(self._split_operands(operand))
                    location += parts_count * 2
                else:
                    # DB/DM — считаем длину
                    db_parts = self._split_operands(operand)
                    total = 0
                    for part in db_parts:
                        part = part.strip()
                        # zasm: <expr> — считаем символы
                        if part.startswith('<') and part.endswith('>'):
                            total += len(part) - 2
                            continue
                        # M80: N dup(value)
                        dup_m = re.match(r'^(\S+)\s+dup\s*\(.+\)$', part, re.IGNORECASE)
                        if dup_m:
                            total += self.expr_parser.parse(dup_m.group(1), line_num)
                            continue
                        if part.startswith("'"):
                            _eq = part.find("'", 1)
                            if _eq > 0:
                                total += len(self._decode_string_escapes(part[1:_eq]))
                            else:
                                total += 1
                        elif part.startswith('"'):
                            _eq = part.find('"', 1)
                            if _eq > 0:
                                total += len(self._decode_string_escapes(part[1:_eq]))
                            else:
                                total += 1
                        else:
                            total += 1
                    location += total
                self.pc = location
                continue

            # Обычная инструкция — используем полную таблицу и кодирование
            _mnemonics = self._get_mnemonics()
            if mnemonic in _mnemonics:
                opcode, fmt, size = _mnemonics[mnemonic]
                # БАГ #1: ALU-команды формата 'r' с immediate-операндом — 2 байта,
                # а не 1 (в таблице size=1 для reg-формы). Без этого pass 1
                # занижает смещения всех последующих символов.
                if fmt == 'r' and operand:
                    op_u = operand.strip().upper()
                    if ',' in op_u:
                        # ASxxxx 2-операндная форма "cmp a, #5" -> immediate
                        size = 2
                    else:
                        op_clean = op_u.lstrip('#').strip()
                        _REG_OPS = ('A', 'B', 'C', 'D', 'E', 'H', 'L', 'M',
                                    'BC', 'DE', 'HL', 'PSW')
                        if op_clean not in _REG_OPS:
                            size = 2
                elif fmt == 'r,r' and operand:
                    # FIX #2: MOV r, #imm - r, imm (2 bytes)
                    _rr_parts = [p.strip() for p in operand.split(',', 1)]
                    if len(_rr_parts) == 2:
                        _src = _rr_parts[1].strip().upper().lstrip('#').strip()
                        _REG_OPS_RR = ('A', 'B', 'C', 'D', 'E', 'H', 'L', 'M',
                                       'BC', 'DE', 'HL', 'PSW')
                        if _src not in _REG_OPS_RR:
                            size = 2
                location += size
                self.pc = location
            elif (mnemonic not in ALL_MNEMONICS
                    and re.match(r'^\.{0,2}[A-Za-z0-9_][A-Za-z0-9_$%]*\)?\]?$',
                                 mnemonic)):
                # Неизвестная мнемоника-идентификатор (TDL-макрос/процедура,
                # не заданная в 808macro.asm): no-op с предупреждением и
                # байтом-заглушкой (сборка не падает).
                self.warnings.append(
                    f"L{line_num}: мнемоника '{mnemonic}' не определена — no-op "
                    f"(TDL-макрос/метка; задайте семантику в 808macro.asm)")
                location += 1
                self.pc = location
            else:
                # Неизвестная инструкция
                self._error(line_num, f"Неизвестная мнемоника: {mnemonic}")
                location += 1
                self.pc = location

        # Закрыть последнюю секцию (создать _SIZE и _END символы)
        # Это нужно для forward-ссылок в EQU на размер последней секции
        if self._current_section:
            _prev_name, _prev_start, _prev_auto, _prev_size_expr = self._current_section
            if _prev_auto:
                _prev_size = location - _prev_start
            elif _prev_size_expr:
                try:
                    _prev_size = self.expr_parser.parse(_prev_size_expr, 0)
                except Exception:
                    _prev_size = location - _prev_start
            else:
                _prev_size = location - _prev_start
            self.symbols[_prev_name.upper() + '_SIZE'] = _prev_size
            self.symbols[_prev_name.upper() + '_END'] = _prev_start + _prev_size
            # Pad location to fixed section size (pass 1: only advance location)
            if not _prev_auto and _prev_size_expr:
                try:
                    _fixed_size = self.expr_parser.parse(_prev_size_expr, 0)
                    _actual_size = location - _prev_start
                    if _actual_size < _fixed_size:
                        location = _prev_start + _fixed_size
                        self.pc = location
                except Exception:
                    pass
            self._current_section = None

        # 3. Второй проход — генерация кода
        # Process pending EQU directives (forward references to section symbols)
        for _iter in range(10):
            _resolved = False
            _remaining = []
            for _eq_label, _eq_operand in self._pending_equ:
                _idents = re.findall(r'\b[A-Za-z_][A-Za-z0-9_]*\b', _eq_operand)
                _all_defined = all(_i.upper() in self.symbols or _i in self.symbols for _i in _idents)
                if _all_defined:
                    try:
                        _val = self.expr_parser.parse(_eq_operand, 0)
                        self.symbols[_eq_label] = _val
                        self.equ_symbols.add(_eq_label)
                        _resolved = True
                    except Exception:
                        _remaining.append((_eq_label, _eq_operand))
                else:
                    _remaining.append((_eq_label, _eq_operand))
            self._pending_equ = _remaining
            if not self._pending_equ or not _resolved:
                break
        # Re-evaluate all section addresses now that pending EQUs are resolved
        for _sec_name, _sec_addr_expr in self._section_addr_exprs:
            if _sec_addr_expr != '*':
                try:
                    _addr = self.expr_parser.parse(_sec_addr_expr, 0)
                    self._section_addresses[_sec_name.upper()] = _addr
                    self.symbols[_sec_name.upper()] = _addr
                except Exception:
                    pass
        
        # Fix label addresses for sections whose addresses were corrected
        for _lbl, (_sec_name, _sec_start) in self._label_section.items():
            _sec_upper = _sec_name.upper()
            if _sec_upper in self._section_addresses:
                _new_sec_addr = self._section_addresses[_sec_upper]
                _old_sec_addr = _sec_start
                if _new_sec_addr != _old_sec_addr:
                    _delta = _new_sec_addr - _old_sec_addr
                    self.symbols[_lbl] = self.symbols[_lbl] + _delta

        self.binary = bytearray()
        self.listing = []
        location = 0
        self.pc = 0
        self._write_pos = 0
        self._current_section = None
        # Базовый адрес: логический адрес, соответствующий байту 0 бинарного образа.
        # Бинарный образ начинается с origin (как в zasm), а не с адреса 0.
        self._base_offset = 0

        for text, line_num, fname in processed_lines:
            stripped = self._strip_comment(text).strip()
            if not stripped or stripped.startswith(';'):
                continue

            # Метка
            label, is_global, rest = self._parse_label(stripped)
            if label:
                if not rest:
                    continue
                stripped = rest

            parts = stripped.split(None, 1)
            mnemonic = parts[0].upper()
            if mnemonic.startswith('.'):
                mnemonic = mnemonic[1:]
            operand = parts[1] if len(parts) > 1 else ''

            # TDL псевдо-опкоды (VEDIT): no-op с предупреждением
            if mnemonic in TDL_PSEUDO_OPS:
                self.warnings.append(
                    f"L{line_num}: ТDL-псевдо-опкод '{mnemonic}' — no-op "
                    f"(задайте семантику в 808macro.asm)")
                continue

            # TDL: висячие закрывающие скобки скобочного IF/REPT — no-op
            if mnemonic in (']', ')'):
                continue

            # TDL: дисбалансная хвостовая скобка в операнде (закрывающая
            # скобка, приклеенная к вызову макроса, напр. 'H)') — обрезать,
            # иначе валидация регистра/пары падает. Сбалансированные '(HL)'
            # не затрагиваются.
            if operand:
                _sani = operand.rstrip(')]').strip()
                if _sani and (operand.count(')') > operand.count('(')
                              or operand.count(']') > operand.count('[')):
                    operand = _sani

            # ORG
            if mnemonic in ('ORG', '.ORG'):
                self.expr_parser.pc = location
                new_loc = self.expr_parser.parse(operand, line_num)
                if location == 0 and self._write_pos == 0:
                    # Первый ORG: бинарный образ начинается с new_loc (как в zasm),
                    # без заполнения нулями от адреса 0.
                    self._base_offset = new_loc
                    location = new_loc
                    self.pc = location
                    # _write_pos остаётся 0
                else:
                    if new_loc > location:
                        # Fill gap with target fill byte
                        self._write(bytearray([self._ds_fill]) * (new_loc - location))
                    elif new_loc < location:
                        # ORG backwards: overwrite existing bytes (paging)
                        self._write_pos = new_loc - self._base_offset
                        if len(self.binary) > self._write_pos:
                            del self.binary[self._write_pos:]
                    location = new_loc
                    self.pc = location
                    self._write_pos = location - self._base_offset
                continue

            # ASxxxx directives: .area, .module, .list, .nlist, .globl
            if mnemonic in ('AREA', 'MODULE', 'LIST', 'NLIST'):
                continue
            if mnemonic == 'GLOBL':
                continue

            # EXPORT / PUBLIC (pass 2: no-op)
            if mnemonic in ('EXPORT', 'PUBLIC', '.EXPORT', '.PUBLIC'):
                continue

            # IMPORT / EXTERN / EXTRN (pass 2: no-op)
            if mnemonic in ('IMPORT', 'EXTERN', 'EXTRN', '.IMPORT', '.EXTERN', '.EXTRN'):
                continue

            # #code SECTION, ADDRESS, SIZE - section (zasm)
            if mnemonic == 'CODE' or stripped.startswith('#code'):
                code_parts = [p.strip() for p in self._split_operands(operand)] if operand else []
                if not code_parts and label:
                    code_parts = [label]
                sec_name = label if label else (code_parts[0] if code_parts else '')
                sec_addr = code_parts[1] if len(code_parts) > 1 else '*'
                sec_size = code_parts[2] if len(code_parts) > 2 else '*'
                
                # Determine new section address (use pre-computed if available)
                new_location = location
                if sec_name and sec_name.upper() in self._section_addresses:
                    new_location = self._section_addresses[sec_name.upper()]
                elif sec_addr != '*':
                    new_location = self.expr_parser.parse(sec_addr, line_num)

                # Первая секция: бинарный образ начинается с new_location (как в zasm)
                if location == 0 and self._write_pos == 0:
                    self._base_offset = new_location
                
                # Set new section symbol FIRST so prev section size expr can reference it
                if sec_name:
                    self.symbols[sec_name.upper()] = new_location
                
                # Close previous section (now size expressions can reference new section)
                if self._current_section:
                    prev_name, prev_start, prev_auto, prev_size_expr = self._current_section
                    if prev_auto:
                        prev_size = location - prev_start
                    elif prev_size_expr:
                        try:
                            prev_size = self.expr_parser.parse(prev_size_expr, line_num)
                        except Exception:
                            prev_size = location - prev_start
                    else:
                        prev_size = location - prev_start
                    self.symbols[prev_name.upper() + '_SIZE'] = prev_size
                    self.symbols[prev_name.upper() + '_END'] = prev_start + prev_size
                    # Pad to fixed section size (pass 2: add bytes)
                    if not prev_auto and prev_size_expr:
                        try:
                            fixed_size = self.expr_parser.parse(prev_size_expr, line_num)
                            actual_size = location - prev_start
                            if actual_size < fixed_size:
                                self._write(bytearray([self._ds_fill]) * (fixed_size - actual_size))
                        except Exception:
                            pass
                
                location = new_location
                self.pc = location
                auto_size = (sec_size == '*')
                self._current_section = (sec_name, location, auto_size, sec_size if not auto_size else None)
                continue

            # EQU/DEF — обновляем символ (для REPT с переопределением)
            if mnemonic in ('EQU', '.EQU', 'DEFL', '=', '==', 'DEF', '.DEF'):
                if label:
                    self.expr_parser.pc = location
                    value = self.expr_parser.parse(operand, line_num)
                    self.symbols[label.upper()] = value
                    self.equ_symbols.add(label.upper())
                continue
            # EQU/DEF без извлечённой метки
            m_eq = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\s+(?:EQU|DEF|DEFL)\s+(.*)', stripped, re.IGNORECASE)
            if m_eq:
                eq_label = m_eq.group(1)
                eq_operand = m_eq.group(2)
                self.expr_parser.pc = location
                _idents = re.findall(r'\b[A-Za-z_][A-Za-z0-9_]*\b', eq_operand)
                _all_defined = all(_i.upper() in self.symbols or _i in self.symbols for _i in _idents)
                if _all_defined:
                    value = self.expr_parser.parse(eq_operand, line_num)
                    self.symbols[eq_label.upper()] = value
                    self.equ_symbols.add(eq_label.upper())
                else:
                    self._pending_equ.append((eq_label.upper(), eq_operand))
                continue

            # REPT/ENDM — no-op
            if mnemonic in ('REPT', 'ENDM', '.REPT', '.ENDM'):
                continue
            # DS / DSW (optional: DS N,fill); DSW — слова: 2 байта на элемент (TDL)
            if mnemonic in ('DS', '.DS', 'SPACE', '.SPACE', 'DSW', '.DSW'):
                self.expr_parser.pc = location
                ds_parts = self._split_operands(operand)
                count = self.expr_parser.parse(ds_parts[0], line_num)
                if mnemonic == 'DSW':
                    count *= 2
                fill = self._ds_fill
                if len(ds_parts) > 1:
                    fill = self.expr_parser.parse(ds_parts[1], line_num) & 0xFF
                self._write(bytearray([fill] * count))
                self.listing.append((location, bytes([fill] * count), text.strip()))
                location += count
                self.pc = location
                continue

            # DC/DCS — TDL-директивы данных: смешанный список (pass 2)
            if mnemonic in ('DC', 'DCS'):
                _dc_data = bytearray()
                for _dc_part in self._split_data_list(operand):
                    if _dc_part.startswith('[') and _dc_part.endswith(']'):
                        _dc_inner = _dc_part[1:-1].strip()
                        if _dc_inner.upper() == 'CR':
                            _dc_data.append(0x0D)
                        elif _dc_inner.upper() == 'LF':
                            _dc_data.append(0x0A)
                        else:
                            try:
                                _dc_data.append(self.expr_parser.parse(_dc_inner, line_num) & 0xFF)
                            except Exception:
                                _dc_data.append(0)
                    elif _dc_part.startswith("'") or _dc_part.startswith('"'):
                        _qch = _dc_part[0]
                        _eq = _dc_part.find(_qch, 1)
                        if _eq > 0:
                            _dc_data.extend(self._decode_string_escapes(_dc_part[1:_eq]))
                        else:
                            _dc_data.extend(self._decode_string_escapes(_dc_part.lstrip("'\"")))
                    else:
                        try:
                            _dc_data.append(self.expr_parser.parse(_dc_part, line_num) & 0xFF)
                        except Exception:
                            _dc_data.append(0)
                self._write(_dc_data)
                self.listing.append((location, bytes(_dc_data), text.strip()))
                location += len(_dc_data)
                self.pc = location
                continue

            # DB/DM
            if mnemonic in ('DB', 'DM', '.DB', '.DM', 'BYTE'):
                data = self._parse_db(operand, line_num)
                self._write(data)
                self.listing.append((location, bytes(data), text.strip()))
                location += len(data)
                self.pc = location
                continue

            if mnemonic in ('DW', '.DW', 'WORD'):
                data = self._parse_dw(operand, line_num)
                self._write(data)
                self.listing.append((location, bytes(data), text.strip()))
                location += len(data)
                self.pc = location
                continue

            # INCBIN — include binary file
            if mnemonic in ('INCBIN', '.INCBIN'):
                bin_filename = operand.strip().strip('"').strip("'")
                if not bin_filename:
                    self._error(line_num, 'INCBIN: missing filename')
                    continue
                # Resolve path relative to source file directory
                src_dir = os.path.dirname(self._filename) if self._filename else '.'
                bin_path = bin_filename if os.path.isabs(bin_filename) else os.path.join(src_dir, bin_filename)
                if not os.path.exists(bin_path):
                    self._error(line_num, f'INCBIN: file not found: {bin_path}')
                    continue
                try:
                    with open(bin_path, 'rb') as bf:
                        bin_data = bf.read()
                    self._write(bytearray(bin_data))
                    self.listing.append((location, bytes(bin_data), text.strip()))
                    location += len(bin_data)
                    self.pc = location
                except Exception as e:
                    self._error(line_num, f'INCBIN: error reading {bin_path}: {e}')
                continue

            # XDEF/XREF/SECTION/IF/ENDIF/ELSE/LOCAL/ENDLOCAL/ERROR — no-op
            # Директивы типа процессора: .8080/.8085/.asm8080/.asm8085/CPU
            if mnemonic in ('8080', 'ASM8080'):
                self.cpu_type = "i8080"
                self.cpu_set_by_directive = True
                continue
            if mnemonic in ('8085', 'ASM8085'):
                self.cpu_type = "i8085"
                self.cpu_set_by_directive = True
                continue
            if mnemonic == 'CPU':
                _cpu_arg = operand.strip().lower().replace('i', '').replace('.', '')
                self.cpu_type = "i8085" if _cpu_arg == '8085' else "i8080"
                self.cpu_set_by_directive = True
                continue
            # .I8080 — TDL-директива процессора (аналог CPU i8080, pass 2)
            if mnemonic == 'I8080':
                self.cpu_type = "i8080"
                self.cpu_set_by_directive = True
                continue
            if mnemonic in ('XDEF', 'XREF', 'SECTION', '.XDEF', '.XREF', '.SECTION',
                           'IF', 'ENDIF', 'ELSE', 'LOCAL', 'ENDLOCAL', 'ERROR',
                           '.IF', '.ENDIF', '.ELSE', '.LOCAL', '.ENDLOCAL', '.ERROR',
                           'CPU', 'ASEG', 'CSEG', 'DSEG', 'BSEG', 'PAGE',
                           'PABS', 'PHEX', 'LADDR', 'SALL', 'TITLE', '.TITLE',
                           'ENDR', 'DATA', 'BLKB', 'DISKDEF', 'IRP', 'ASSERT',
                           'DEFW', '.DATA', '.BLKB', '.DISKDEF', '.IRP', '.ASSERT',
                           '.DEFW', '#DATA', '#ASSERT', 'ASMPC', 'MACRO', 'ALIGN', '.ALIGN',
                           'BLOCK', '.BLOCK', 'ENDBLOCK', '.ENDBLOCK',
                            'INCBIN', '.INCBIN'):
                continue
            # END (optional: END [start])
            if mnemonic in ('END', '.END'):
                break

            # Обычная инструкция — полная кодировка через MNEMONICS
            _mnemonics = self._get_mnemonics()
            if mnemonic in _mnemonics:
                opcode, fmt, size = _mnemonics[mnemonic]
                operands = self._split_operands(operand) if operand else []
                code = self._encode_instruction(mnemonic, opcode, fmt, operands, line_num)
                if code is not None:
                    self._write(code)
                    location += len(code)
                else:
                    self._write(bytearray(size))
                    location += size
                self.pc = location
            elif (mnemonic not in ALL_MNEMONICS
                    and re.match(r'^\.{0,2}[A-Za-z0-9_][A-Za-z0-9_$%]*\)?\]?$',
                                 mnemonic)):
                # Неизвестная мнемоника-идентификатор: no-op + байт-заглушка.
                self.warnings.append(
                    f"L{line_num}: мнемоника '{mnemonic}' не определена — no-op "
                    f"(TDL-макрос/метка; задайте семантику в 808macro.asm)")
                self._write(bytes([0x00]))
                location += 1
                self.pc = location
            else:
                self._error(line_num, f"Неизвестная мнемоника: {mnemonic}")
                self._write(bytes([0x00]))
                location += 1
                self.pc = location

        # Close last section (create _SIZE symbol)
        if self._current_section:
            prev_name, prev_start, prev_auto, prev_size_expr = self._current_section
            if prev_auto:
                prev_size = location - prev_start
            elif prev_size_expr:
                try:
                    prev_size = self.expr_parser.parse(prev_size_expr, line_num)
                except Exception:
                    prev_size = location - prev_start
            else:
                prev_size = location - prev_start
            self.symbols[prev_name.upper() + '_SIZE'] = prev_size
            self.symbols[prev_name.upper() + '_END'] = prev_start + prev_size
            # Pad to fixed section size (pass 2: add bytes)
            if not prev_auto and prev_size_expr:
                try:
                    fixed_size = self.expr_parser.parse(prev_size_expr, line_num)
                    actual_size = location - prev_start
                    if actual_size < fixed_size:
                        self._write(bytearray([self._ds_fill]) * (fixed_size - actual_size))
                        location = prev_start + fixed_size
                        self.pc = location
                except Exception:
                    pass
            self._current_section = None

        # Таблица символов в исходном регистре (не UPPER) для вывода
        _symbols_out = {}
        for _k, _v in self.symbols.items():
            _symbols_out[self._symbol_case.get(_k, _k)] = _v
        result = AsmResult(
            success=len(self.errors) == 0,
            binary=bytes(self.binary[:self._write_pos]) if self._write_pos < len(self.binary) else bytes(self.binary),
            symbols=_symbols_out,
            # origin = адрес байта 0 бинарного образа (_base_offset), а не адрес
            # первого ORG: если код размещался ДО первого ORG (классика: код с
            # адреса 0, затем ORG OVERLY выше), метки ранней части имеют адреса
            # ниже первого ORG и не должны отбрасываться в obj (offset = addr - origin).
            origin=self._base_offset,
            errors=list(self.errors),
            warnings=list(self.warnings),
            listing=list(self.listing),
            exports=[self._symbol_case.get(_k, _k) for _k in self._exports],
            imports=[self._symbol_case.get(_k, _k) for _k in self._imports],
            global_labels={self._symbol_case.get(_k, _k) for _k in self._global_labels},

            relocations=list(self._relocations),
            end_address=location,
            case_sensitive=self.case_sensitive
        )
        # Генерация map-файла при успешной сборке
        if result.success:
            from .mapfile import generate_map
            # Track EQU symbols for map filtering
            result.equ_symbols = self.equ_symbols
            result.map_text = generate_map(result, source_name=filename)
        return result

    # ---------------------------------------------------------
    # КОДИРОВАНИЕ ИНСТРУКЦИЙ
    # ---------------------------------------------------------

    # ---------------------------------------------------------
    # Отслеживание переносов (relocations)
    # ---------------------------------------------------------

    def _is_import_symbol(self, operand_str: str) -> str | None:
        """Если операнд — чистая ссылка на импортированный символ, вернуть его имя (UPPER)."""
        t = operand_str.strip()
        if re.match(r'^(?:\$[0-9]+|[A-Za-z_][A-Za-z0-9_]*)$', t):
            upper = self._sym_key(t)
            if upper in self._imports:
                return upper
        return None

    def _parse_label_addend(self, op_str: str):
        """Разобрать 'label' или 'label+/-N' (включая $N локальные метки)
        в (LABEL_KEY, addend). Возвращает None если не подходит."""
        op_str = op_str.strip()
        m = re.match(r'^(\$[0-9]+|[A-Za-z_][A-Za-z0-9_]*)\s*([+-])\s*#?(-?\d+)$', op_str)
        if m:
            label = m.group(1)
            num = int(m.group(3))
            if m.group(2) == '-':
                num = -num
            return self._sym_key(label), num
        if re.match(r'^(?:\$[0-9]+|[A-Za-z_][A-Za-z0-9_]*)$', op_str):
            return self._sym_key(op_str), 0
        return None

    def _track_relocation(self, offset: int, size: int, symbol: str, addend: int = 0):
        """Записать запись переноса (offset от начала бинарного буфера)."""
        self._relocations.append((offset, size, symbol, addend))

    def _encode_instruction(self, mnemonic: str, opcode: int, fmt: str,
                            operands: list[str], line_num: int) -> bytearray | None:
        """Кодирует одну инструкцию. Возвращает байты или None при ошибке."""

        # Алиасы (НЕ каноничные 8080): STAX H/L = MOV M,A (0x77), LDAX H/L = MOV A,M (0x7E).
        # 0x22=SHLD, 0x2A=LHLD — каноничные. Такты: 7 (MOV). Hover: MOV M,A / MOV A,M.
        if fmt == 'rp' and len(operands) >= 1:
            _op = operands[0].strip().upper()
            if _op in ('H', 'L', 'HL'):
                if mnemonic == 'STAX':
                    return bytearray([0x77])  # MOV M, A
                if mnemonic == 'LDAX':
                    return bytearray([0x7E])  # MOV A, M

        if fmt == '':
            return bytearray([opcode])

        if fmt == 'r':
            if len(operands) < 1:
                self._error(line_num, f"{mnemonic}: ожидается регистр")
                return bytearray([opcode])
            # ASxxxx 2-operand form: "cmp a, #5" -> CPI 5
            if len(operands) >= 2:
                op2_upper = operands[1].strip().upper()
                if op2_upper not in REGISTERS and op2_upper not in ('BC', 'DE', 'HL', 'PSW'):
                    ALU_IMM2 = {'ADD': 0xC6, 'ADC': 0xCE, 'SUB': 0xD6, 'SBB': 0xDE, 
                                'ANA': 0xE6, 'XRA': 0xEE, 'ORA': 0xF6, 'CMP': 0xFE, }
                    if mnemonic in ALU_IMM2:
                        val = self._parse_operand(operands[1], line_num, allow_current=True)
                        if val is not None:
                            return bytearray([ALU_IMM2[mnemonic], val & 0xFF])
            # Check if operand is a valid register; if not, try immediate (ALU ops)
            op_upper = operands[0].strip().upper()
            if op_upper in REGISTERS or op_upper in ('BC', 'DE', 'HL', 'PSW'):
                reg_code = self._get_reg_code(operands[0], line_num)
                if mnemonic in ('INR', 'DCR'):
                    return bytearray([opcode + reg_code * 8])
                return bytearray([opcode | reg_code])
            # Not a register — try as immediate value (ALU d8 forms)
            ALU_IMM_OPCODES = {'ADD': 0xC6, 'ADC': 0xCE, 'SUB': 0xD6, 'SBB': 0xDE,
                               'ANA': 0xE6, 'XRA': 0xEE, 'ORA': 0xF6, 'CMP': 0xFE}
            if mnemonic in ALU_IMM_OPCODES:
                val = self._parse_operand(operands[0], line_num, allow_current=True)
                if val is not None:
                    return bytearray([ALU_IMM_OPCODES[mnemonic], val & 0xFF])
            # Fall through to error
            reg_code = self._get_reg_code(operands[0], line_num)
            if mnemonic in ('INR', 'DCR'):
                return bytearray([opcode + reg_code * 8])
            return bytearray([opcode | reg_code])

        if fmt == 'r,r':
            if len(operands) < 2:
                self._error(line_num, f"{mnemonic}: ожидается два регистра")
                return bytearray([opcode])
            # ASxxxx: mov a, #5 -> MVI A, 5
            src_upper = operands[1].strip().upper()
            if mnemonic == 'MOV' and src_upper not in REGISTERS and src_upper not in ('BC', 'DE', 'HL', 'PSW'):
                dst_code = self._get_reg_code(operands[0], line_num)
                val = self._parse_operand(operands[1], line_num, allow_current=True)
                if val is not None:
                    return bytearray([0x06 | (dst_code << 3), val & 0xFF])
            dst = self._get_reg_code(operands[0], line_num)
            src = self._get_reg_code(operands[1], line_num)
            return bytearray([opcode | (dst << 3) | src])

        if fmt == 'rp':
            if len(operands) < 1:
                self._error(line_num, f"{mnemonic}: ожидается пара регистров")
                return bytearray([opcode])
            rp_code = self._get_rp_code(operands[0], line_num, use_psw=False)
            return bytearray([opcode | (rp_code << 4)])

        if fmt == 'rpsw':
            if len(operands) < 1:
                self._error(line_num, f"{mnemonic}: ожидается пара регистров")
                return bytearray([opcode])
            op_u = operands[0].strip().upper()
            if op_u in ('A', 'PSW'):
                rp_code = 3
            else:
                rp_code = self._get_rp_code(operands[0], line_num, use_psw=True)
            return bytearray([opcode | (rp_code << 4)])

        if fmt == 'd8':
            if len(operands) < 1:
                self._error(line_num, f"{mnemonic}: ожидается операнд")
                return bytearray([opcode, 0x00])
            val = self._parse_operand(operands[0], line_num, allow_current=True)
            if val is None:
                self._error(line_num, f"Невозможно вычислить: {operands[0]}")
                val = 0
            if val < 0:
                self._error(line_num, f"{mnemonic}: отрицательное значение 0x{val:X}")
            # Для IN/OUT порт может быть 16-битным (Z80) — берём младший байт
            return bytearray([opcode, val & 0xFF])

        if fmt == 'd16':
            if len(operands) < 1:
                self._error(line_num, f"{mnemonic}: ожидается адрес")
                return bytearray([opcode, 0x00, 0x00])
            val = self._parse_operand(operands[0], line_num, allow_current=True)
            if val is None:
                self._error(line_num, f"Невозможно вычислить: {operands[0]}")
                val = 0
            sym = self._is_import_symbol(operands[0])
            if sym is not None:
                self._track_relocation(self._write_pos + 1, 2, sym)
            else:
                parsed = self._parse_label_addend(operands[0])
                if parsed is not None:
                    upper, addend = parsed
                    if upper not in self.symbols:
                        # Undefined symbol → import
                        self._imports.add(upper)
                        self._track_relocation(self._write_pos + 1, 2, upper, addend)
                    elif self._relocatable:
                        # Defined local symbol in relocatable mode → relocation
                        self._track_relocation(self._write_pos + 1, 2, upper, addend)
            return bytearray([opcode, val & 0xFF, (val >> 8) & 0xFF])

        if fmt == 'r,d8':
            if len(operands) < 2:
                # zasm: "MVI B 8" без запятой — пробуем разбить по пробелу
                if len(operands) == 1 and ' ' in operands[0]:
                    parts = operands[0].split(None, 1)
                    if len(parts) == 2:
                        operands = parts
            if len(operands) < 2:
                self._error(line_num, f"{mnemonic}: ожидается регистр и операнд")
                return bytearray([opcode, 0x00])
            reg_code = self._get_reg_code(operands[0], line_num)
            val = self._parse_operand(operands[1], line_num, allow_current=True)
            if val is None:
                self._error(line_num, f"Невозможно вычислить: {operands[1]}")
                val = 0
            if val < 0:
                self._error(line_num, f"{mnemonic}: отрицательное значение 0x{val:X}")
            return bytearray([opcode | (reg_code << 3), val & 0xFF])

        if fmt == 'rp,d16':
            if len(operands) < 2:
                self._error(line_num, f"{mnemonic}: ожидается пара и адрес")
                return bytearray([opcode, 0x00, 0x00])
            rp_code = self._get_rp_code(operands[0], line_num, use_psw=False)
            val = self._parse_operand(operands[1], line_num, allow_current=True)
            if val is None:
                self._error(line_num, f"Невозможно вычислить: {operands[1]}")
                val = 0
            sym = self._is_import_symbol(operands[1])
            if sym is not None:
                self._track_relocation(self._write_pos + 1, 2, sym)
            else:
                parsed = self._parse_label_addend(operands[1])
                if parsed is not None:
                    upper, addend = parsed
                    if upper not in self.symbols:
                        # Undefined symbol → import
                        self._imports.add(upper)
                        self._track_relocation(self._write_pos + 1, 2, upper, addend)
                    elif self._relocatable:
                        # Defined local symbol in relocatable mode → relocation
                        self._track_relocation(self._write_pos + 1, 2, upper, addend)
            return bytearray([opcode | (rp_code << 4), val & 0xFF, (val >> 8) & 0xFF])

        if fmt == 'rst':
            if len(operands) < 1:
                self._error(line_num, "RST: ожидается номер 0-7")
                return bytearray([opcode])
            val = self._parse_operand(operands[0], line_num, allow_current=False)
            if val is None:
                self._error(line_num, f"Невозможно вычислить: {operands[0]}")
                val = 0
            if val < 0 or val > 7:
                self._error(line_num, f"RST: номер должен быть 0-7, получено {val}")
                val = 0
            return bytearray([opcode | ((val & 7) << 3)])

        self._error(line_num, f"Неизвестный формат: {fmt}")
        return bytearray([opcode])

    # ---------------------------------------------------------
    # ПАРСИНГ ОПЕРАНДОВ
    # ---------------------------------------------------------

    def _parse_operand(self, operand_str: str, line_num: int,
                       allow_current: bool = False) -> int | None:
        """
        Парсит операнд и возвращает его числовое значение.

        Поддерживает:
          - Числовые литералы: 0xFF, 0FFH, 255, 101101B, 177Q
          - Метки: LABEL
          - Текущий адрес: $
          - Простые выражения: LABEL + 5, LABEL - 3, $ + 10

        Args:
            operand_str: строка операнда
            line_num: номер строки (для ошибок)
            allow_current: разрешить использование $

        Returns:
            Числовое значение или None при ошибке.
        """
        operand_str = operand_str.strip()
        if not operand_str:
            self._error(line_num, "Пустой операнд")
            return None

        # Синхронизируем pc в парсере выражений
        self.expr_parser.pc = self.pc

        # Текущий адрес ($)
        if operand_str == '$':
            if allow_current:
                return self.pc
            self._error(line_num, "$ недопустим в этом контексте")
            return None

        # Character literal: 'X' -> ASCII value
        if len(operand_str) >= 2 and operand_str[0] in ("'", '"') and operand_str[-1] == operand_str[0]:
            inner = operand_str[1:-1]
            if len(inner) == 1:
                return ord(inner)
            # Escape sequences
            if inner.startswith('\\'):
                esc = inner[1]
                esc_map = {'n': 0x0A, 't': 0x09, 'r': 0x0D, '0': 0x00}
                if esc in esc_map:
                    return esc_map[esc]
                return ord(esc)
            # Multi-char string: return first char
            return ord(inner[0])

        # Пробуем как число или выражение через ExpressionParser
        # Подставляем $ текущим адресом
        expr_str = operand_str
        # ASxxxx: $N — локальная метка (НЕ текущий адрес). Резолвим напрямую,
        # чтобы не подставлять pc вместо '$'.
        if re.match(r'^\$\d+$', expr_str):
            if expr_str in self.symbols:
                return self.symbols[expr_str]
            self.warnings.append(f"L{line_num}: Неопределённая метка: {expr_str}")
            return 0
        if allow_current and '$' in expr_str:
            # Заменяем только standalone $ (текущий адрес), но НЕ $N (локальные метки)
            expr_str = re.sub(r'\$(?!\d)', str(self.pc), expr_str)
        # Простой идентификатор без операторов — предупреждение если не определён
        if re.match(r'^(?:\$[0-9]+|[A-Za-z_][A-Za-z0-9_]*)$', expr_str):
            in_defines = any(expr_str.lower() == d.lower() for d in self.defines)
            if self._sym_key(expr_str) not in self.symbols and not in_defines:
                # H04-D001: hex/B/Q/D-литералы с суффиксом (AAH, ABCDH, 1011B)
                # не должны считаться неопределённой меткой — сначала parse_number
                num = parse_number(expr_str)
                if num is not None:
                    return num
                # Warning, не error: файл может быть "нижним" (включается в другой)
                self.warnings.append(f"L{line_num}: Неопределённая метка: {expr_str}")
                return 0
        try:
            return self.expr_parser.parse(expr_str, line_num)
        except Exception:
            pass

        # Пробуем как выражение: метка +/- число
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)\s*([+\-])\s*(.+)$', operand_str)
        if m:
            label = self._sym_key(m.group(1))
            op = m.group(2)
            rest_str = m.group(3).strip()

            # Проверяем, что метка определена
            if label not in self.symbols:
                self._error(line_num, f"Неопределённая метка: {label}")
                return None

            base_val = self.symbols[label]

            # Остаток может быть числом или $
            if rest_str == '$' and allow_current:
                rest_val = self.pc
            else:
                rest_val = parse_number(rest_str)
                if rest_val is None:
                    self._error(line_num, f"Невозможно вычислить: {rest_str}")
                    return None

            if op == '+':
                return base_val + rest_val
            else:
                return base_val - rest_val

        # Пробуем как метку
        label = self._sym_key(operand_str)
        if label in self.symbols:
            return self.symbols[label]

        # Символьный литерал 'X'
        if len(operand_str) == 3 and operand_str.startswith("'") and operand_str.endswith("'"):
            return ord(operand_str[1])

        self._error(line_num, f"Неопределённая метка или неверный операнд: {operand_str}")
        return None

    @staticmethod
    def _decode_string_escapes(s: str) -> bytes:
        r"""Декодировать escape-последовательности в строковом литерале.
        Поддерживает: \n, \t, \r, \0, \\, \\' , \\" , \xNN.
        Остальные символы — как есть (ASCII)."""
        result = bytearray()
        i = 0
        while i < len(s):
            ch = s[i]
            if ch == '\\' and i + 1 < len(s):
                nxt = s[i + 1]
                if nxt == 'n':
                    result.append(0x0A); i += 2; continue
                elif nxt == 't':
                    result.append(0x09); i += 2; continue
                elif nxt == 'r':
                    result.append(0x0D); i += 2; continue
                elif nxt == '0':
                    result.append(0x00); i += 2; continue
                elif nxt == '\\':
                    result.append(0x5C); i += 2; continue
                elif nxt == "'":
                    result.append(0x27); i += 2; continue
                elif nxt == '"':
                    result.append(0x22); i += 2; continue
                elif nxt == 'x' and i + 3 < len(s):
                    try:
                        result.append(int(s[i + 2:i + 4], 16)); i += 4; continue
                    except ValueError:
                        pass
                else:
                    # Неизвестный escape — оставляем как есть
                    result.append(ord(ch)); i += 1; continue
            else:
                result.append(ord(ch) & 0xFF); i += 1
        return bytes(result)

    def _parse_db(self, operand, line_num):
        """Разобрать DB/DM (байты)"""
        result = bytearray()
        parts = self._split_operands(operand)
        for part in parts:
            part = part.strip()
            if not part:
                continue
            # zasm: <expr> — литеральный текст
            if part.startswith('<') and part.endswith('>'):
                content = part[1:-1]
                result.extend(content.encode('ascii', errors='replace'))
                continue
            # M80: N dup(value)
            dup_m = re.match(r'^(\S+)\s+dup\s*\((.+)\)$', part, re.IGNORECASE)
            if dup_m:
                count = self.expr_parser.parse(dup_m.group(1), line_num)
                value = self.expr_parser.parse(dup_m.group(2).strip(), line_num) & 0xFF
                result.extend(bytearray([value] * count))
                continue
            # Специальные макросы zasm
            if part == '__date__':
                result.extend(self._now.strftime('%Y-%m-%d').encode('ascii'))
                continue
            if part == '__TIME__':
                result.extend(self._now.strftime('%H:%M:%S').encode('ascii'))
                continue
            # Строковый литерал в одинарных кавычках
            if part.startswith("'"):
                end_quote = part.find("'", 1)
                if end_quote > 0:
                    remaining = part[end_quote+1:].strip()
                    if remaining:
                        # Expression like 'D'+80H: evaluate char_value + offset
                        char_val = ord(part[1:end_quote])
                        expr = f"{char_val}{remaining}"
                        value = self.expr_parser.parse(expr, line_num)
                        result.append(value & 0xFF)
                    else:
                        result.extend(self._decode_string_escapes(part[1:end_quote]))
                    continue
            # Строковый литерал в двойных кавычках
            if part.startswith('"'):
                end_quote = part.find('"', 1)
                if end_quote > 0:
                    result.extend(self._decode_string_escapes(part[1:end_quote]))
                    continue
            # Скобочный литерал [expr] (TDL): [00], [CR], [LF], [SYM]
            if part.startswith('[') and part.endswith(']'):
                _inner = part[1:-1].strip()
                if _inner.upper() == 'CR':
                    result.append(0x0D)
                elif _inner.upper() == 'LF':
                    result.append(0x0A)
                else:
                    try:
                        result.append(self.expr_parser.parse(_inner, line_num) & 0xFF)
                    except Exception:
                        result.append(0)
                continue

            # Числовое выражение
            if part.upper() == 'CR':
                result.append(0x0D)
                continue
            if part.upper() == 'LF':
                result.append(0x0A)
                continue
            try:
                value = self.expr_parser.parse(part, line_num)
                result.append(value & 0xFF)
            except Exception:
                result.append(0x00)
        return result

    def _parse_dw(self, operand, line_num):
        """Разобрать DW (слова, little-endian)."""
        result = bytearray()
        parts = self._split_operands(operand)
        for part in parts:
            _p = part.strip()
            # Скобочный литерал [expr] (TDL) в DW
            if _p.startswith('[') and _p.endswith(']'):
                _p = _p[1:-1].strip()
            value = self.expr_parser.parse(_p, line_num)
            result.append(value & 0xFF)
            result.append((value >> 8) & 0xFF)
            sym = self._is_import_symbol(_p)
            if sym is not None:
                self._track_relocation(self._write_pos + len(result) - 2, 2, sym)
            else:
                parsed = self._parse_label_addend(_p)
                if parsed is not None:
                    upper, addend = parsed
                    if upper not in self.symbols:
                        # Undefined symbol → import
                        self._imports.add(upper)
                        self._track_relocation(self._write_pos + len(result) - 2, 2, upper, addend)
                    elif self._relocatable:
                        # Defined local symbol in relocatable mode → relocation
                        self._track_relocation(self._write_pos + len(result) - 2, 2, upper, addend)
        return result

    # ---------------------------------------------------------
    # КОДЫ РЕГИСТРОВ
    # ---------------------------------------------------------

    def _get_reg_code(self, reg_str: str, line_num: int) -> int:
        """Код регистра (3 бита). Поддерживает пары как одиночные (zasm)."""
        reg = reg_str.strip().upper()
        if reg in REGISTERS:
            return REGISTERS[reg]
        # zasm: пара регистров как одиночный (MOV M,DE -> MOV M,E)
        pair_to_low = {'BC': 'C', 'DE': 'E', 'HL': 'L', 'PSW': 'A'}
        if reg in pair_to_low:
            return REGISTERS[pair_to_low[reg]]
        self._error(line_num, f"Неверный регистр: {reg_str}")
        return 0

    def _get_rp_code(self, rp_str: str, line_num: int, use_psw: bool) -> int:
        """Код пары регистров (2 бита). Поддерживает одиночные как пары (zasm)."""
        rp = rp_str.strip().upper()
        table = REG_PAIRS_PSW if use_psw else REG_PAIRS
        if rp in table:
            return table[rp]
        # zasm: одиночный регистр как пара (LXI A,4 -> LXI PSW,4)
        reg_to_pair = {'B': 'BC', 'C': 'BC', 'D': 'DE', 'E': 'DE',
                       'H': 'HL', 'L': 'HL', 'A': 'PSW'}
        if rp in reg_to_pair:
            pair = reg_to_pair[rp]
            if pair in table:
                return table[pair]
            # PSW/SP alias
            if pair == 'PSW' and 'SP' in table:
                return table['SP']
            if pair == 'SP' and 'PSW' in table:
                return table['PSW']
        self._error(line_num, f"Неверная пара регистров: {rp_str}")
        return 0

    # ---------------------------------------------------------
    # ЭМИССИЯ КОДА
    # ---------------------------------------------------------

    def _emit(self, data: bytearray, addr: int, source_line: str):
        """Добавить байты в выходной буфер."""
        for b in data:
            self._write(bytes([b & 0xFF]))
        if source_line:
            self.listing.append((addr, bytes(data), source_line))
        self.pc += len(data)

    # ---------------------------------------------------------
    # ОШИБКИ
    # ---------------------------------------------------------

    def _error(self, line_num: int, message: str):
        """Добавить ошибку сборки."""
        self.errors.append(AsmError(
            line=line_num,
            message=message,
            source=self._filename,
        ))

    def _split_operands(self, operand):
        """Разбить операнды по запятым (с учётом кавычек и <...>)"""
        parts = []
        current = ''
        in_quotes = False
        quote_char = None
        angle_depth = 0

        for ch in operand:
            if angle_depth > 0:
                current += ch
                if ch == '<':
                    angle_depth += 1
                elif ch == '>':
                    angle_depth -= 1
            elif ch in ('"', "'") and not in_quotes:
                in_quotes = True
                quote_char = ch
                current += ch
            elif ch == quote_char and in_quotes:
                in_quotes = False
                current += ch
            elif ch == '<' and not in_quotes:
                angle_depth = 1
                current += ch
            elif ch == ',' and not in_quotes:
                parts.append(current)
                current = ''
            else:
                current += ch

        if current:
            parts.append(current)

        return parts

    def _split_data_list(self, operand):
        """Разбить операнды директивы данных (DC/DCS) по запятым И пробелам,
        с учётом кавычек, <...> и [...] (TDL-списки данных)."""
        parts = []
        cur = ''
        in_quotes = False
        quote_char = None
        bracket_depth = 0
        for ch in operand:
            if bracket_depth > 0:
                cur += ch
                if ch in '[<':
                    bracket_depth += 1
                elif ch in ']>':
                    bracket_depth -= 1
            elif ch in ('"', "'") and not in_quotes:
                in_quotes = True
                quote_char = ch
                cur += ch
            elif ch == quote_char and in_quotes:
                in_quotes = False
                cur += ch
            elif ch in '[<':
                bracket_depth = 1
                cur += ch
            elif ch in (',', ' ', '\t') and not in_quotes:
                if cur.strip():
                    parts.append(cur.strip())
                cur = ''
            else:
                cur += ch
        if cur.strip():
            parts.append(cur.strip())
        return parts


# =============================================================
# УДОБНАЯ ФУНКЦИЯ ДЛЯ БЫСТРОГО ИСПОЛЬЗОВАНИЯ
# =============================================================

def assemble(source: str, filename: str = "", now=None, cpu_type: str = "i8080",
             case_sensitive: bool = False) -> AsmResult:
    """Ассемблировать исходный код: вернуть результат сборки.

    :param source: исходный текст программы
    :param filename: имя файла (для сообщений об ошибках и поиска #include)
    :param now: фиксированная дата для __date__/__time__ (воспроизводимость)
    :param cpu_type: "i8080" (по умолчанию) или "i8085"; директива CPU в коде может переопределить
    """
    asm = Assembler(now=now)
    asm.cpu_type = cpu_type
    asm.case_sensitive = case_sensitive
    return asm.assemble(source, filename)


# =============================================================
# Командная строка (CLI) — автономная сборка без GUI
# =============================================================

def _hexdump(data: bytes, start: int = 0, width: int = 16) -> str:
    """Короткий hexdump для вывода в консоль."""
    lines = []
    for off in range(0, len(data), width):
        chunk = data[off:off + width]
        hexs = ' '.join(f'{b:02X}' for b in chunk)
        asc = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
        lines.append(f"  {start + off:04X}: {hexs:<{width * 3}}  {asc}")
    return '\n'.join(lines)


def _run_selftest() -> int:
    """Встроенный самопроверочный тест (запускается без аргументов)."""
    test_source = """
; Встроенный самопроверочный тест ассемблера i8080
        ORG 0100H
START:  MVI A, 55H        ; записать 0x55 в A
        OUT 01H           ; вывод на порт 1
        MVI B, 0FFH       ; B = FF
        MVI C, 0AH        ; C = 0A
LOOP:   DCR B             ; B = B - 1
        JNZ LOOP          ; повторять, пока B != 0
        LDA DATA          ; загрузить из памяти
        STA DATA+1        ; сохранить в DATA+1
        CALL SUBR         ; вызвать подпрограмму
        HLT               ; остановка

SUBR:   INR A             ; A = A + 1
        RET               ; возврат

DATA:   DB 42H, 'A', 10010110B
        DW 1234H
        DS 10
        END
"""
    result = assemble(test_source, "test.asm")
    if result.success:
        print(f"[OK] Self-test assembled: {len(result.binary)} bytes")
        print(f"     Origin: 0x{result.origin:04X}")
        print(f"     End:    0x{result.end_address:04X}")
        print(f"     Symbols: {result.symbols}")
        print(f"     Binary: {result.binary.hex(' ')}")
        return 0
    print("[FAIL] Self-test errors:")
    for err in result.errors:
        print(f"     {err}")
    return 1


def _cli_main(argv=None) -> int:
    """Точка входа CLI ассемблера (автономная сборка без GUI)."""
    import argparse
    try:
        from version import __version__ as _ver
    except Exception:
        _ver = "dev"

    parser = argparse.ArgumentParser(
        prog="assemble8080",
        description="i8080-5 CI two-pass assembler (Intel 8080/8085) — command-line mode (no GUI).",
    )
    parser.add_argument("sources", nargs="*", help="Input .asm/.mac/.s source file(s)")
    parser.add_argument("-o", "--output", help="Output binary file (default: <input>.bin)")
    parser.add_argument("-m", "--map", dest="map_file", help="Output map file (default: <input>.map)")
    parser.add_argument("--obj", help="Output object file (default: <input>.obj)")
    parser.add_argument("--cpu", choices=["8080", "8085"], default="8080",
                        help="CPU type (default: 8080)")
    parser.add_argument("--case-sensitive", action="store_true",
                        help="Label names are case-sensitive (i and I are different). "
                             "Default: case-insensitive (original case preserved in output).")
    parser.add_argument("--lnk", help="Link script (.lnk) for multi-file linking")
    parser.add_argument("--hex", action="store_true", help="Print hexdump of output")
    parser.add_argument("--list", action="store_true", help="Print listing (address, bytes, source)")
    parser.add_argument("--symbols", action="store_true", help="Print symbol table")
    parser.add_argument("-q", "--quiet", action="store_true", help="Quiet mode (only errors)")
    parser.add_argument("--version", action="version", version=f"i8080-5 CI assembler {_ver}")
    args = parser.parse_args(argv)

    # Без аргументов (ни файлов, ни --lnk) — самопроверка (назад-совместимо)
    if not args.sources and not args.lnk:
        return _run_selftest()

    cpu_type = "i8085" if args.cpu == "8085" else "i8080"
    exit_code = 0

    # --- Режим линковки по .lnk-скрипту ---
    if args.lnk:
        from .linker import link_from_script
        lr = link_from_script(args.lnk)
        if not lr.success:
            print("[FAIL] Linking:")
            for e in lr.errors:
                print(f"     {e}")
            return 1
        out = args.output or (os.path.splitext(args.lnk)[0] + ".bin")
        with open(out, 'wb') as f:
            f.write(lr.binary)
        if not args.quiet:
            print(f"[OK] Linked {len(lr.binary)} bytes -> {out}")
        if args.map_file and lr.map_text:
            from .mapfile import save_map_file
            save_map_file(args.map_file, lr.map_text)
            if not args.quiet:
                print(f"     -> {args.map_file}")
        if args.hex:
            print(_hexdump(lr.binary, start=lr.origin))
        return 0

    # --- Режим сборки файлов ---
    for src in args.sources:
        if not os.path.isfile(src):
            print(f"[FAIL] File not found: {src}")
            exit_code = 1
            continue
        with open(src, 'r', encoding='utf-8', errors='replace') as f:
            source = f.read()
        result = assemble(source, filename=src, cpu_type=cpu_type,
                          case_sensitive=args.case_sensitive)

        if not result.success:
            print(f"[FAIL] {src}:")
            for e in result.errors:
                print(f"     {e}")
            exit_code = 1
            continue

        base = os.path.splitext(src)[0]
        out_bin = args.output or (base + ".bin")
        with open(out_bin, 'wb') as f:
            f.write(result.binary)

        if not args.quiet:
            print(f"[OK] {src}: {len(result.binary)} bytes, "
                  f"origin=0x{result.origin:04X}, symbols={len(result.symbols)}")
            for w in result.warnings:
                print(f"     (warn) {w}")
            print(f"     -> {out_bin}")

        # map-файл
        map_out = args.map_file or (base + ".map")
        if result.map_text:
            from .mapfile import save_map_file
            save_map_file(map_out, result.map_text)
            if not args.quiet:
                print(f"     -> {map_out}")

        # объектный файл
        if args.obj:
            from .objfile import obj_from_asm_result, save_obj
            obj = obj_from_asm_result(result, source_name=src)
            save_obj(args.obj, obj)
            if not args.quiet:
                print(f"     -> {args.obj}")

        if args.symbols:
            print("     Symbols:")
            for name, addr in sorted(result.symbols.items(), key=lambda kv: kv[1]):
                print(f"       {name:20s} 0x{addr:04X}")

        if args.list:
            print("     Listing:")
            for addr, data, sline in result.listing:
                print(f"       {addr:04X}: {data.hex(' '):<12} {sline}")

        if args.hex:
            print(_hexdump(result.binary, start=result.origin))

    return exit_code


if __name__ == "__main__":
    import sys
    # Надёжная кодировка вывода: Windows cp1251-консоль не знает эмодзи/UTF-8
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    sys.exit(_cli_main())
