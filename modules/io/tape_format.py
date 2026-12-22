# -*- coding: utf-8 -*-
"""Форматы ленты (кассетного носителя) для Микро-80 и Радио-86РК.

Каждая машина имеет свой формат представления файла на ленте:

Микро-80 (протокол монитора TapeReadByte/TapeWriteByte, побитовый, MSB-first):
    [leader 0x00 ×8] [маркер 0xE6] [checksum_lo] [checksum_hi]
    [len_lo] [len_hi] ([filename_len] [filename...]) [data...]
    Контрольная сумма — 16-битная аддитивная сумма байтов данных (с переносом).
    Имя файла в поток не передаётся (по умолчанию) — задаётся оператором.

Радио-86РК (побайтовый формат с контрольной суммой):
    [len_lo] [len_hi] ([filename_len] [filename...]) [data...] [checksum]
    Основная особенность — контрольная сумма: 8-битная аддитивная сумма байтов
    данных (с переносом, modulo 256). Имя файла может передаваться в потоке.

Формат имени файла (общий, когда включён):
    [filename_len: 1 байт] [ASCII-байты имени без завершающего NUL]

Контрольная сумма Радио-86РК считается по всем байтам данных (без заголовка и
без самого байта контрольной суммы). Для Микро-80 сумма — 16-битная по данным.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple


# ---------------------------------------------------------------------------
# Вспомогательные функции побитового/байтового представления
# ---------------------------------------------------------------------------

def bytes_to_bits_msb(data: bytes) -> list:
    """Каждый байт → 8 бит, старший бит вперёд (протокол монитора)."""
    bits = []
    for byte in data:
        for i in range(7, -1, -1):
            bits.append((byte >> i) & 1)
    return bits


def bits_to_bytes_msb(bits) -> bytes:
    """8 бит (старший вперёд) → байт; хвост < 8 бит дополняется нулями."""
    out = bytearray()
    acc = 0
    count = 0
    for b in bits:
        acc = (acc << 1) | (b & 1)
        count += 1
        if count == 8:
            out.append(acc)
            acc = 0
            count = 0
    if count:
        out.append(acc << (8 - count))
    return bytes(out)


def checksum8(data: bytes) -> int:
    """8-битная аддитивная контрольная сумма (переполнение modulo 256).

    Основная особенность формата Радио-86РК.
    """
    s = 0
    for b in data:
        s = (s + b) & 0xFF
    return s


def checksum16(data: bytes) -> Tuple[int, int]:
    """16-битная аддитивная контрольная сумма (возврат lo, hi).

    Используется в формате Микро-80 (как в CH: sum по данным).
    """
    s = 0
    for b in data:
        s = (s + b) & 0xFFFF
    return (s & 0xFF, (s >> 8) & 0xFF)


# ---------------------------------------------------------------------------
# Базовый класс формата
# ---------------------------------------------------------------------------

@dataclass
class TapeImage:
    """Результат разбора образа ленты: имя файла (если передано) и данные."""
    filename: Optional[str] = None
    data: bytes = b""
    load_address: Optional[int] = None
    meta: dict = field(default_factory=dict)


class TapeFormat:
    """Базовый формат ленты. Подклассы задают байтовую раскладку."""

    name = "base"
    # Передаётся ли имя файла в поток по умолчанию
    default_include_filename = False
    # Есть ли в формате поле адреса загрузки
    has_load_address = False

    def encode(self, filename: str, data: bytes,
               include_filename: Optional[bool] = None,
               load_address: Optional[int] = None) -> bytearray:
        raise NotImplementedError

    def decode(self, image: bytes) -> TapeImage:
        raise NotImplementedError

    # -- общие хелперы поля имени файла -----------------------------------
    @staticmethod
    def _pack_filename(filename: Optional[str]) -> bytearray:
        if filename is None:
            return bytearray()
        raw = filename.encode("ascii", errors="replace")
        return bytearray([len(raw)]) + raw

    @staticmethod
    def _unpack_filename(buf: bytes, pos: int) -> Tuple[Optional[str], int]:
        """Прочитать поле имени файла; вернуть (имя или None, новая позиция)."""
        if pos >= len(buf):
            return None, pos
        n = buf[pos]
        pos += 1
        if n == 0 or pos + n > len(buf):
            return None, pos
        name = buf[pos:pos + n].decode("ascii", errors="replace")
        return name, pos + n


# ---------------------------------------------------------------------------
# Формат Микро-80
# ---------------------------------------------------------------------------

class Micro80Format(TapeFormat):
    """Формат ленты Микро-80 (побитовый протокол монитора, маркер E6).

    Раскладка образа:
        [0x00 ×8]      — короче-лидер (как 256×0x00 в CH, но короче)
        [0xE6]         — маркер синхронизации (TapeReadByte, D=0xFF)
        [ck_lo, ck_hi] — 16-битная сумма данных
        [len_lo, len_hi] — длина данных
        [filename_len][filename...] — если include_filename
        [data...]      — байты файла
    """

    name = "micro80"
    default_include_filename = False
    has_load_address = False
    LEADER = bytes([0x00] * 8)
    MARKER = 0xE6

    def encode(self, filename: str, data: bytes,
               include_filename: Optional[bool] = None,
               load_address: Optional[int] = None) -> bytearray:
        if include_filename is None:
            include_filename = self.default_include_filename
        ck_lo, ck_hi = checksum16(data)
        out = bytearray(self.LEADER)
        out.append(self.MARKER)
        out.append(ck_lo)
        out.append(ck_hi)
        out.append(len(data) & 0xFF)
        out.append((len(data) >> 8) & 0xFF)
        if include_filename:
            out += self._pack_filename(filename)
        out += data
        return out

    def decode(self, image: bytes) -> TapeImage:
        pos = 0
        # Пропустить лидер 0x00
        while pos < len(image) and image[pos] == 0x00:
            pos += 1
        # Маркер (опционально)
        marker = None
        if pos < len(image) and image[pos] == self.MARKER:
            marker = image[pos]
            pos += 1
        # Контрольная сумма (16 бит)
        if pos + 2 > len(image):
            return TapeImage(data=image)  # неформатированный образ
        ck_lo, ck_hi = image[pos], image[pos + 1]
        pos += 2
        # Длина
        if pos + 2 > len(image):
            return TapeImage(data=image)
        length = image[pos] | (image[pos + 1] << 8)
        pos += 2
        # Имя файла (если есть)
        filename = None
        if pos + length < len(image):
            # Имя присутствует, если после него ещё есть данные для КС на длину имени + печатаемый ASCII — пробуем
            maybe_name, new_pos = self._unpack_filename(image, pos)
            if maybe_name is not None and new_pos + length <= len(image):
                filename = maybe_name
                pos = new_pos
        # Данные
        data = image[pos:pos + length] if length else image[pos:]
        # Проверка контрольной суммы (если данных ровно `length`)
        meta = {"marker": marker, "checksum_ok": None}
        if len(data) == length:
            exp_lo, exp_hi = checksum16(data)
            meta["checksum_ok"] = (exp_lo == ck_lo and exp_hi == ck_hi)
        return TapeImage(filename=filename, data=data, meta=meta)


# ---------------------------------------------------------------------------
# Формат Радио-86РК
# ---------------------------------------------------------------------------

class Radio86Format(TapeFormat):
    """Формат ленты Радио-86РК (побайтовый с 8-битной контрольной суммой).

    Раскладка образа:
        [len_lo, len_hi]           — длина данных
        [filename_len][filename...] — если include_filename
        [data...]                  — байты файла
        [checksum]                 — 8-битная аддитивная сумма данных (особенность)
    """

    name = "radio86rk"
    default_include_filename = True
    has_load_address = False   # файл — просто данные; адрес загрузки не требуется

    def encode(self, filename: str, data: bytes,
               include_filename: Optional[bool] = None,
               load_address: Optional[int] = None) -> bytearray:
        if include_filename is None:
            include_filename = self.default_include_filename
        out = bytearray()
        out.append(len(data) & 0xFF)
        out.append((len(data) >> 8) & 0xFF)
        if include_filename:
            out += self._pack_filename(filename)
        out += data
        out.append(checksum8(data))   # контрольная сумма — основная особенность
        return out

    def decode(self, image: bytes) -> TapeImage:
        if len(image) < 2:
            return TapeImage(data=image)
        length = image[0] | (image[1] << 8)
        pos = 2
        filename = None
        if pos + length + 1 < len(image):
            maybe_name, new_pos = self._unpack_filename(image, pos)
            if maybe_name is not None and new_pos + length + 1 <= len(image):
                filename = maybe_name
                pos = new_pos
        # Последний байт — контрольная сумма
        if pos + length + 1 <= len(image):
            data = image[pos:pos + length]
            ck = image[pos + length]
        else:
            data = image[pos:]
            ck = None
        meta = {"checksum_ok": None}
        if ck is not None and len(data) == length:
            meta["checksum_ok"] = (checksum8(data) == ck)
        return TapeImage(filename=filename, data=data, meta=meta)


# ---------------------------------------------------------------------------
# Реестр форматов
# ---------------------------------------------------------------------------

_FORMATS = {
    "micro80": Micro80Format(),
    "radio86rk": Radio86Format(),
}


def get_format(machine: str) -> TapeFormat:
    """Вернуть формат по имени машины: 'micro80' или 'radio86rk'."""
    key = (machine or "").lower().replace("-", "").replace("_", "")
    if key in ("micro80", "микро80", "микро80"):
        return _FORMATS["micro80"]
    if key in ("radio86rk", "radio86", "радио86рк", "радио86"):
        return _FORMATS["radio86rk"]
    # Мягкая фолбэк-логика
    if "radio" in key or "радио" in key:
        return _FORMATS["radio86rk"]
    return _FORMATS["micro80"]


def list_machines():
    """Список доступных машин для виджета."""
    return [
        ("micro80", "Микро-80"),
        ("radio86rk", "Радио-86РК"),
    ]