# -*- coding: utf-8 -*-
"""TapePort — ленточный интерфейс (магнитофон) Микро-80.

Аппаратная основа (дизассемблер roms/micro80_monitor.bin):
  TapeReadByte  = F806 -> FD95: побитовое ЧТЕНие порта 0x01 (ожидание фронта,
                                bit0 = данные, bit1 = тактовый фронт).
  TapeWriteByte = F80C -> FDE6: побитовая ЗАПИСЬ в порт 0x01 (2 фазы на бит:
                                ~bit, bit; порядок битов MSB-first).
  (inc/syscalls.inc: TapeReadByte EQU 0F806H, TapeWriteByte EQU 0F80CH.)

Ленточный интерфейс относится к той же PPI-системе ввода-вывода Микро-80, что и
клавиатура: лента — дочернее устройство PPI (иерархия через connect_to_ppi).
Инверсия диапазона портов (аппаратная инверсия шины адреса Микро-80) выполняется
в родительском устройстве (PPI, port_invert = true); самому TapePort отдельный
параметр инверсии не требуется — это один порт, для него инверсия тривиальна.
Данные ленты идут по порту 0x01 (побитовый протокол монитора IN/OUT 01H).

Модель порта 0x01 (побитовая, протокол монитора):
  OUT 01h: захват бита перфоратора; вторая фаза пары = бит данных -> в очередь
           считывателя (loopback: записанное читается обратно — лента только что
           перфорируется и считывается).
  IN 01h:  данные на bit0, тактовый фронт на bit1 (каждое чтение != предыдущего);
           бит данных стабилен в течение двух чтений.

device_config: type = "tape", name = "Tape", ppi_device = "PPI", base_port = 0x01.
"""

from .iodevice import IODevice


class TapePort(IODevice):
    """Ленточный интерфейс Микро-80: побитовый чтение/запись порта 0x01.

    Один порт (base_port .. base_port + 0). Захватывает поток перфоратора
    (OUT 01h) и отдаёт поток считывателя (IN 01h). При loopback=True записанные
    биты данных автоматически подаются на чтение (самодостаточная проверка
    "запись -> чтение" без внешнего источника ленты).
    """

    def __init__(self, base_port=0x01, name="Tape", loopback=True):
        super().__init__(base_port, 1, name)
        self.loopback = loopback
        self._ppi = None
        self.raw_bits = []
        self.reader_bits = []
        self.reader = None
        self._w = 0
        self._r = 0
        self._write_buffer = bytearray()
        self._read_buffer = bytearray()
        self._read_index = 0
        self._marker_sync = False
        self._marker_matches = 0

    def _capture_bit(self, value):
        """Половина бита: перфопульс, затем данные (MSB-first для feed_bytes)."""
        self.raw_bits.append(value & 1)
        self._w += 1
        if self.loopback and self._w % 2 == 0:
            # вторая фаза пары = бит данных; байты собираются MSB-first
            self._write_buffer.append(value & 1)
            if len(self._write_buffer) == 8:
                byte = 0
                for b in self._write_buffer:
                    byte = (byte << 1) | b
                self._write_buffer = []
                self._read_buffer.append(byte)

    def io_write(self, port, value):
        self._capture_bit(value)

    def io_read(self, port):
        """1 sync + 8 пар (ожидание фронта, задержка) на байт; 0x80 — маркер E6/19."""
        source = self.reader if self.reader is not None else self._read_buffer
        if self._read_index >= len(source):
            bit = 1
        else:
            bit = source[self._read_index] & 1
        phase = self._r % 17
        self._r += 1
        if self._marker_sync:
            # Маркер E6=0x00 или 19=0x01, затем MVI D,09 и ещё восемь бит данных.
            if phase == 0:
                if bit == (1 if self._marker_matches == 0 else 0):
                    self._marker_matches += 1
                return bit | (0x80 if self._marker_matches else 0)
            if phase == 1:
                return 0x80 if self._marker_matches >= 2 else bit
            if self._marker_matches >= 2 and phase in (2, 3):
                self._read_index += 1
                return bit | 0x80
            return bit
        if phase == 0:
            return 0x80 if bit else 0
        if phase in (2, 3):
            self._read_index += 1
            return bit | 0x80
        return bit

    def connect_to_ppi(self, ppi):
        self._ppi = ppi

    def decode_punch(self):
        """Байты перфорации OUT, MSB-first; неполный последний байт отброшен."""
        bits = self.raw_bits[1::2]
        out = bytearray()
        for i in range(0, len(bits) - 7, 8):
            byte = 0
            for bit in bits[i:i + 8]:
                byte = (byte << 1) | (bit & 1)
            out.append(byte)
        return bytes(out)

    def feed_bytes(self, data, msb_first=True):
        """Записать готовый поток в обе очереди; feed_bytes не заменяет приём с OUT."""
        data = bytes(data)
        self.reader = bytearray(data)
        for byte in data:
            for i in range(7, -1, -1) if msb_first else range(8):
                bit = (byte >> i) & 1
                self._capture_bit(~bit & 1)  # фаза 1: инвертированный бит
                self._capture_bit(bit)        # фаза 2: бит данных

    def capture_reader(self):
        return bytes(self._read_buffer)

    def reset(self):
        self.raw_bits = []
        self.reader_bits = []
        self.reader = None
        self._w = 0
        self._r = 0
        self._write_buffer = bytearray()
        self._read_buffer = bytearray()
        self._read_index = 0
        self._marker_sync = False
        self._marker_matches = 0

    def get_state(self):
        return {
            "name": self.name,
            "base_port": self.base_port,
            "ppi": self._ppi.name if self._ppi else None,
            "punch_bits": len(self.raw_bits),
            "reader_queue": len(self._read_buffer),
        }