"""
Object file format for i8080-5 CI linker.

Formats: JSON i8080-obj-v1 (canonical), classic ASCII (Intel HEX-style),
OMF-80 lite (binary typed records). load_obj auto-detects by first bytes.
Each object file contains:
- Binary data (hex string)
- Origin address
- Symbol table (local + exported)
- Import list (undefined symbols)
- Relocation entries (address patches for linker)
"""
import json
import os
from dataclasses import dataclass, field
from typing import Optional


OBJ_FORMAT_VERSION = "i8080-obj-v1"


@dataclass
class Relocation:
    """A relocation entry: patch at offset with symbol's address."""
    offset: int      # Byte offset from section origin
    size: int        # 1 or 2 bytes
    symbol: str      # Symbol name to resolve
    addend: int = 0  # Additive constant added to symbol address


@dataclass
class ObjectFile:
    """Parsed object file."""
    name: str = ""
    source: str = ""
    org: int = 0
    size: int = 0
    data: bytes = b""
    symbols: dict = field(default_factory=dict)       # {name: offset_from_org}
    exports: list = field(default_factory=list)       # [name]
    imports: list = field(default_factory=list)       # [name]
    relocations: list = field(default_factory=list)   # [Relocation]
    data_lines: list = field(default_factory=list)    # [[offset, size, src], ...] DB/DW/DS
    case_sensitive: bool = False                      # True = регистр лейблов значим

    def symbol_address(self, name: str) -> Optional[int]:
        """Get absolute address of a symbol in this object."""
        if name in self.symbols:
            return self.org + self.symbols[name]
        return None


def save_obj(path: str, obj: ObjectFile, fmt: str = 'json'):
    """Save object file to disk.

    fmt='json'    — канонический формат i8080-obj-v1 (полная информация);
    fmt='classic' — классический ASCII OBJ (Intel HEX-стиль, см. ниже);
                    relocations/data_lines/case_sensitive/source не выражаются.
    """
    if fmt == 'json':
        d = {
            "format": OBJ_FORMAT_VERSION,
            "name": obj.name,
            "source": obj.source,
            "org": obj.org,
            "size": obj.size,
            "data": obj.data.hex(),
            "symbols": obj.symbols,
            "exports": obj.exports,
            "imports": obj.imports,
            "relocations": [
                {"offset": r.offset, "size": r.size, "symbol": r.symbol, "addend": r.addend}
                for r in obj.relocations
            ],
            "data_lines": [
                {"offset": o, "size": s, "src": t}
                for (o, s, t) in obj.data_lines
            ],
            "case_sensitive": obj.case_sensitive,
        }
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(d, f, indent=2)
    elif fmt == 'classic':
        text = _classic_encode(obj)
        with open(path, 'w', encoding='ascii', newline='') as f:
            f.write(text)
    elif fmt == 'omf80':
        blob = _omf80_encode(obj)
        with open(path, 'wb') as f:
            f.write(blob)
    else:
        raise ValueError(f'Unknown object format: {fmt}')


# ---------------------------------------------------------------------------
# Классический OBJ: ASCII-строки :LLTTAAAA<data…><CC> + CRLF (стиль Intel HEX).
#   LL — число байтов записи после LL (тип + адрес + данные);
#   CC — контрольная сумма: (LL + сумма байтов записи) & 0xFF == 0;
#   типы: 00 = данные (AAAA = абсолютный адрес первого байта),
#         01 = EOF (AAAA = 0000), 10 = символ (AAAA = адрес, данные = ASCII-имя),
#         11 = внешний символ (AAAA = 0000, данные = имя).
# ---------------------------------------------------------------------------

CLASSIC_DATA_REC = 0x00
CLASSIC_EOF_REC = 0x01
CLASSIC_SYMBOL_REC = 0x10
CLASSIC_EXTERN_REC = 0x11
CLASSIC_MAX_DATA = 16  # байт данных на запись type-00


def _classic_line(rtype: int, addr: int, payload: bytes) -> str:
    """Собрать одну строку записи классического OBJ."""
    body = bytes([rtype]) + (addr & 0xFFFF).to_bytes(2, 'big') + payload
    ll = len(body)
    cc = (-(ll + sum(body))) & 0xFF
    hexstr = ''.join(f'{b:02X}' for b in [ll] + list(body) + [cc])
    return ':' + hexstr


def _classic_encode(obj: ObjectFile) -> str:
    """ObjectFile → текст классического OBJ."""
    lines = []
    for i in range(0, len(obj.data), CLASSIC_MAX_DATA):
        chunk = obj.data[i:i + CLASSIC_MAX_DATA]
        lines.append(_classic_line(CLASSIC_DATA_REC, obj.org + i, chunk))
    for name in sorted(obj.symbols):
        payload = name.encode('ascii', 'replace')
        lines.append(_classic_line(CLASSIC_SYMBOL_REC,
                                   obj.org + obj.symbols[name], payload))
    for name in obj.imports:
        lines.append(_classic_line(CLASSIC_EXTERN_REC, 0,
                                   name.encode('ascii', 'replace')))
    lines.append(_classic_line(CLASSIC_EOF_REC, 0, b''))
    return '\r\n'.join(lines) + '\r\n'


def _load_obj_json(text: str) -> ObjectFile:
    """Разбор канонического JSON (i8080-obj-v1)."""
    d = json.loads(text)
    if not isinstance(d, dict):
        raise ValueError('JSON object file: not a JSON object')
    if d.get("format") != OBJ_FORMAT_VERSION:
        raise ValueError(f"Unsupported object format: {d.get('format')}")

    obj = ObjectFile(
        name=d.get("name", ""),
        source=d.get("source", ""),
        org=d.get("org", 0),
        size=d.get("size", 0),
        data=bytes.fromhex(d.get("data", "")),
        symbols=d.get("symbols", {}),
        exports=d.get("exports", []),
        imports=d.get("imports", []),
        case_sensitive=d.get("case_sensitive", False),
    )
    for dl in d.get("data_lines", []):
        obj.data_lines.append([dl["offset"], dl["size"], dl["src"]])
    for r in d.get("relocations", []):
        obj.relocations.append(Relocation(
            offset=r["offset"],
            size=r["size"],
            symbol=r["symbol"],
            addend=r.get("addend", 0),
        ))
    return obj


def _load_obj_classic(text: str, name: str = "") -> ObjectFile:
    """Разбор классического ASCII OBJ (Intel HEX-стиль).

    org выводится как минимальный адрес записей type-00; разрывы между
    сегментами заполняются 0x00; relocations/data_lines/case_sensitive
    не выражаются форматом → пустые/False.
    """
    segments = []    # (addr, bytes)
    sym_addrs = []   # (name, absolute addr)
    imports = []
    seen_eof = False

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if not line.startswith(':'):
            raise ValueError(
                f'Classic OBJ: line does not start with ":" : {line[:24]!r}')
        try:
            b = bytes.fromhex(line[1:])
        except ValueError:
            raise ValueError(
                f'Classic OBJ: non-hex characters in line: {line[:24]!r}')
        if len(b) < 4 or len(b) - 2 != b[0]:
            raise ValueError('Classic OBJ: invalid record length (LL)')
        rtype = b[1]
        addr = (b[2] << 8) | b[3]
        payload = b[4:-1]
        cc = b[-1]
        if (b[0] + sum(b[1:-1]) + cc) & 0xFF != 0:
            raise ValueError('Classic OBJ: invalid checksum')
        if rtype == CLASSIC_DATA_REC:
            segments.append((addr, payload))
        elif rtype == CLASSIC_EOF_REC:
            seen_eof = True
        elif rtype == CLASSIC_SYMBOL_REC:
            sym_addrs.append((payload.decode('ascii', 'replace'), addr))
        elif rtype == CLASSIC_EXTERN_REC:
            imports.append(payload.decode('ascii', 'replace'))
        else:
            raise ValueError(f'Classic OBJ: unknown record type {rtype:02X}')

    if not seen_eof:
        raise ValueError('Classic OBJ: missing EOF record (type 01)')

    if segments:
        org = min(a for a, _ in segments)
        end = max(a + len(d) for a, d in segments)
        buf = bytearray(end - org)
        for a, d in sorted(segments):
            buf[a - org: a - org + len(d)] = d
        data = bytes(buf)
    else:
        org = 0
        data = b''

    symbols = {n: a - org for n, a in sym_addrs}
    return ObjectFile(
        name=name,
        source='',
        org=org,
        size=len(data),
        data=data,
        symbols=symbols,
        exports=sorted(symbols),
        imports=imports,
        relocations=[],
        data_lines=[],
        case_sensitive=False,
    )


# ---------------------------------------------------------------------------
# OMF-80 lite: бинарный формат типизированных записей (семейство Intel OMF).
#   Запись: [type 1B][len 2B LE][data len байт][chk 1B],
#   chk = (-(type + len_lo + len_hi + sum(data))) & 0xFF.
#   Типы: A0/A1 LEDATA (data = [offset 2B LE][payload]), 90/91 PUBDEF
#   (data = [offset 2B LE][ASCII-имя]), 8C EXTDEF (data = ASCII-имя),
#   8A/8B MODEND (терминатор, пустые данные). COMENT 88, SEGDEF 98/99,
#   GRPDEF 9A, FIXUPP 9C/9D, COMDEF B0, COMDAT C2/C3 и неизвестные типы
#   при чтении пропускаются (терпимый приём).
#   org = минимальный LEDATA-offset; разрывы сегментов → 0x00; exports =
#   sorted(symbols); relocations/data_lines/case_sensitive/source — пустые.
# ---------------------------------------------------------------------------

OMF_LEDATA = 0xA0
OMF_PUBDEF = 0x90
OMF_EXTDEF = 0x8C
OMF_MODEND = 0x8B
OMF_MAX_DATA = 240  # байт payload на запись LEDATA


def _omf_rec(rtype: int, data: bytes) -> bytes:
    """Собрать одну запись OMF-80 lite: [type][len LE][data][chk]."""
    body = bytes([rtype]) + len(data).to_bytes(2, 'little') + data
    chk = (-sum(body)) & 0xFF
    return body + bytes([chk])


def _omf80_encode(obj: ObjectFile) -> bytes:
    """ObjectFile → байты OMF-80 lite."""
    recs = []
    for i in range(0, len(obj.data), OMF_MAX_DATA):
        chunk = obj.data[i:i + OMF_MAX_DATA]
        payload = ((obj.org + i) & 0xFFFF).to_bytes(2, 'little') + chunk
        recs.append(_omf_rec(OMF_LEDATA, payload))
    for name in sorted(obj.symbols):
        payload = (((obj.org + obj.symbols[name]) & 0xFFFF).to_bytes(2, 'little')
                   + name.encode('ascii', 'replace'))
        recs.append(_omf_rec(OMF_PUBDEF, payload))
    for name in obj.imports:
        recs.append(_omf_rec(OMF_EXTDEF, name.encode('ascii', 'replace')))
    recs.append(_omf_rec(OMF_MODEND, b''))
    return b''.join(recs)


def _load_obj_omf80(raw: bytes, name: str = '') -> ObjectFile:
    """Разбор бинарного OMF-80 lite (терпимый к неизвестным типам)."""
    segments = []    # (offset, payload)
    sym_addrs = []   # (имя, абсолютный offset)
    imports = []
    seen_end = False

    i = 0
    while i < len(raw):
        if i + 4 > len(raw):
            raise ValueError(f'OMF-80: обрезан заголовок записи на {i}')
        rtype = raw[i]
        ln = raw[i + 1] | (raw[i + 2] << 8)
        if i + 3 + ln + 1 > len(raw):
            raise ValueError(
                f'OMF-80: обрезанные данные записи type {rtype:02X} на {i}')
        data = raw[i + 3:i + 3 + ln]
        chk = raw[i + 3 + ln]
        if (rtype + (ln & 0xFF) + (ln >> 8) + sum(data) + chk) & 0xFF != 0:
            raise ValueError(
                f'OMF-80: битая контрольная сумма записи type {rtype:02X} на {i}')
        if rtype in (OMF_LEDATA, OMF_LEDATA + 1):
            if ln >= 3:
                segments.append((data[0] | (data[1] << 8), data[2:]))
        elif rtype in (OMF_PUBDEF, OMF_PUBDEF + 1):
            if ln >= 3:
                sym_addrs.append((data[2:].decode('ascii', 'replace'),
                                  data[0] | (data[1] << 8)))
        elif rtype == OMF_EXTDEF:
            imports.append(data.decode('ascii', 'replace'))
        elif rtype in (OMF_MODEND, OMF_MODEND - 1):
            seen_end = True
        # COMENT/SEGDEF/GRPDEF/FIXUPP/COMDEF/COMDAT и неизвестные типы — пропуск
        i += 3 + ln + 1

    if not seen_end:
        raise ValueError('OMF-80: отсутствует запись MODEND (8A/8B)')

    if segments:
        org = min(a for a, _ in segments)
        end = max(a + len(d) for a, d in segments)
        buf = bytearray(end - org)
        for a, d in sorted(segments):
            buf[a - org: a - org + len(d)] = d
        data_out = bytes(buf)
    else:
        org = 0
        data_out = b''

    symbols = {n: a - org for n, a in sym_addrs}
    return ObjectFile(
        name=name,
        source='',
        org=org,
        size=len(data_out),
        data=data_out,
        symbols=symbols,
        exports=sorted(symbols),
        imports=imports,
        relocations=[],
        data_lines=[],
        case_sensitive=False,
    )


def load_obj(path: str) -> ObjectFile:
    """Load object file from disk (JSON / классический ASCII / OMF-80 lite).

    Формат определяется автоматически по первым байтам: '{' — JSON,
    ':' — классический ASCII OBJ, иначе — бинарный OMF-80 lite.
    """
    with open(path, 'rb') as f:
        raw = f.read()
    stripped = raw.lstrip()
    if not stripped:
        raise ValueError(f'Empty object file: {path}')
    base = os.path.splitext(os.path.basename(path))[0]
    if stripped.startswith(b'{'):
        return _load_obj_json(stripped.decode('utf-8', 'replace'))
    if stripped.startswith(b':'):
        return _load_obj_classic(stripped.decode('utf-8', 'replace'), base)
    return _load_obj_omf80(raw, base)


def obj_from_asm_result(result, source_name: str = "") -> ObjectFile:
    """Create ObjectFile from AsmResult.
    
    The assembler must have tracked:
    - result.symbols: {name: absolute_address}
    - result.origin: base address
    - result.binary: assembled bytes
    - result._exports: set of exported symbol names (if set)
    - result._imports: set of imported symbol names (if set)
    - result._relocations: list of (offset, size, symbol_name)
    """
    obj = ObjectFile(
        name=os.path.splitext(os.path.basename(source_name))[0] if source_name else "",
        source=source_name,
        org=result.origin,
        size=len(result.binary),
        data=result.binary,
    )
    
    # Convert absolute addresses to offsets from org
    # Skip IMPORT symbols (they're external, not defined in this object)
    import_set = set(getattr(result, 'imports', []))
    for name, addr in result.symbols.items():
        if name in import_set:
            continue  # Don't store external symbols as local
        offset = addr - result.origin
        if offset >= 0:
            obj.symbols[name] = offset
    
    # Get exports/imports/relocations from result
    obj.exports = list(getattr(result, 'exports', []))
    obj.imports = list(getattr(result, 'imports', []))
    obj.case_sensitive = bool(getattr(result, 'case_sensitive', False))
    
    # Data directive lines (DB/DW/DS) for map DATA classification
    for (laddr, lbytes, lsrc) in getattr(result, 'listing', []):
        offset = laddr - result.origin
        if offset >= 0:
            obj.data_lines.append([offset, len(lbytes), lsrc])

    for reloc in getattr(result, 'relocations', []):
        if isinstance(reloc, tuple):
            if len(reloc) == 4:
                offset, size, sym, addend = reloc
                obj.relocations.append(Relocation(offset=offset, size=size, symbol=sym, addend=addend))
            else:
                offset, size, sym = reloc
                obj.relocations.append(Relocation(offset=offset, size=size, symbol=sym))
        elif isinstance(reloc, Relocation):
            obj.relocations.append(reloc)
    
    return obj
