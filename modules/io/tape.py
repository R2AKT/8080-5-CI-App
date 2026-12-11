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
        super().__init__(base_port, 1, name)  # один порт ленты (0x01)
        self.loopback = loopback   # подавать записанные биты данных на чтение
        self._ppi = None            # ссылка на PPI (иерархия устройств, как у клавиатуры)
        self.raw_bits = []         # все bit0 из OUT 01h (фазы перфоратора)
        self.reader_bits = []      # FIFO для IN 01h (биты данных перфоратора)
        self._w = 0                # счётчик записей
        self._r = 0                # счётчик чтений

    def io_write(self, port, value):
        """OUT 01h — фаза перфоратора. Вторая фаза пары несёт бит данных."""
        b = value & 1
        self.raw_bits.append(b)
        self._w += 1
        if self.loopback and self._w % 2 == 0:   # чётная фаза пары = бит данных
            self.reader_bits.append(b)

    def io_read(self, port):
        """IN 01h — bit0 = данные, bit1 = тактовый фронт (каждое чтение != пред.).

        Протокол монитора (TapeReadByte, FD95): на каждый байт — 17 чтений
        (1 sync-чтение + 8 итераций × (edge-wait чтение + post-delay чтение)).
        Ровно 8 бит данных на байт: sync-чтение показывает текущую ячейку, но
        не потребляет бит; данные стабильны в течение двух чтений, поэтому
        индекс ячейки = 8*(номер байта) + (чтение внутри байта)//2.
        Без этой привязки окно приёма дрейфует на полбита на каждый байт.
        """
        idx = 8 * (self._r // 17) + (self._r % 17) // 2
        d = self.reader_bits[idx] if idx < len(self.reader_bits) else 1
        v = (d & 1) | ((self._r % 2) << 1)
        self._r += 1
        return v

    def connect_to_ppi(self, ppi):
        """Подключить ленточный интерфейс к PPI (8255) — иерархия устройств.

        Лента относится к той же PPI-системе ввода-вывода Микро-80, что и
        клавиатура (keyboard8x8). Данные ленты идут по выделенному побитовому
        порту 0x01 (вне диапазона четырёх портов PPI A/B/C/Ctrl @ 0x04-0x07),
        поэтому TapePort владеет собственным портом ленты, а связь с PPI
        устанавливает иерархию: лента — периферия PPI-подсистемы ввода-вывода.
        """
        self._ppi = ppi

    def decode_punch(self):
        """Декодировать захваченный поток перфоратора в байты (MSB-first).

        Биты данных — нечётные позиции raw_bits (вторая фаза каждой пары).
        Возвращает bytes; длина кратна 8 битам на байт.
        """
        bits = self.raw_bits[1::2]      # биты данных (2-я фаза каждой пары)
        out = bytearray()
        for i in range(0, len(bits) - 7, 8):
            byte = 0
            for j in range(8):
                byte = (byte << 1) | bits[i + j]
            out.append(byte)
        return bytes(out)

    def feed_bytes(self, data, msb_first=True):
        """Подать байты в поток чтения (отправка файла на ленту).

        Каждый байт кодируется 8 битами (старший бит вперёд) и добавляется в
        очередь считывателя (reader_bits), откуда их читает монитор через IN 01h.
        Используется виджетом «магнитофон» для выгрузки файла из папки на ленту.
        """
        for byte in data:
            if msb_first:
                for i in range(7, -1, -1):
                    self.reader_bits.append((byte >> i) & 1)
            else:
                for i in range(8):
                    self.reader_bits.append((byte >> i) & 1)

    def capture_reader(self):
        """Вернуть текущий поток считывателя как байты (MSB-first)."""
        out = bytearray()
        acc = 0
        count = 0
        for b in self.reader_bits:
            acc = (acc << 1) | (b & 1)
            count += 1
            if count == 8:
                out.append(acc)
                acc = 0
                count = 0
        if count:
            out.append(acc << (8 - count))
        return bytes(out)

    def reset(self):
        """Сброс: очистить захваченный/читаемый потоки (лента — переносимый носитель)."""
        self.raw_bits = []
        self.reader_bits = []
        self._w = 0
        self._r = 0

    def get_state(self):
        return {
            "name": self.name,
            "base_port": self.base_port,
            "ppi": self._ppi.name if self._ppi else None,
            "punch_bits": len(self.raw_bits),
            "reader_queue": len(self.reader_bits),
        }