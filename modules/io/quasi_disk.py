"""
Квазидиск Микро-80 (электронный "квазидиск" из МПСиС №4, 1984).

Аппаратная основа (docs/mpsis.md, эталон 58eef42):
- Порт 40H (регистр DD1) хранит маску выбора банков дополнительной памяти.
- При запуске в порт пишется FFH — доступ к дополнительной памяти запрещён
  (docs/mpsis.md:25). После завершения операции к доп. памяти снова пишется FFH
  (docs/mpsis.md:27, bios.asm ENDI0).
- Нулевой бит в маске выбирает банк: FE→0, FD→1, FB→2, F7→3, EF→4, DF→5, BF→6,
  7F→7. При сигнале СТК (стековый цикл) основной ОЗУ блокируется (БЛК ВЫХ),
  разрешается соответствующий блок доп. памяти (РАЗР N) (docs/mpsis.md:27).
- Блок — 64 КиБ ОЗУ; имитирует НГМД: 64 дорожки × 8 секторов × 128 байт
  (docs/mpsis.md:29,33-39).

Модель в симуляторе:
- Восемь независимых банков по 64 КиБ (разрежённые dict-хранилища).
- Стек-циклы (PUSH/POP/XTHL/CALL/RET/RST/прерывания) при выбранном банке идут
  в банк; обычные чтения/записи и выборка инструкций — всегда в основную карту,
  даже когда банк выбран (маршрутизация через MemoryBus.read_stack/write_stack).
- Маска по умолчанию 0xFF (перенаправление выключено) — как при запуске ЭВМ.

Соглашение симулятора (не выводится из аппаратуры): для масок с несколькими
нулевыми битами аппаратное поведение в документации не описано; симулятор
детерминированно выбирает банк с младшим нулевым битом. Зафиксировано как
упрощение (NOTES.md).

Reset: маска сбрасывается в 0xFF (перенаправление выкл.), содержимое банков
СОХРАНЯЕТСЯ (квазидиск — энергонезависимое хранилище). Отдельно clear_banks().
"""

from .iodevice import IODevice
from modules.memory.memory_bus import RAMRegion


class QuasiDisk(IODevice):
    """Восемь банков по 64 КиБ; порт 40H — маска выбора банка для стековых циклов."""

    # Документированные маски (один нулевой бит → банк N). Справочно.
    DOCUMENTED_MASKS = {
        0xFE: 0, 0xFD: 1, 0xFB: 2, 0xF7: 3,
        0xEF: 4, 0xDF: 5, 0xBF: 6, 0x7F: 7,
        0xFF: None,  # перенаправление выключено
    }

    def __init__(self, base_port=0x40, name="QuasiDisk",
                 num_banks=8, bank_size=0x10000):
        super().__init__(base_port, 1, name)  # один порт маски (40H)
        self.num_banks = num_banks
        self.bank_size = bank_size
        # Банки: разрежённое хранилище {offset: byte} на каждый банк
        self.banks = [dict() for _ in range(num_banks)]
        # Маска по умолчанию = FF (перенаправление выключено, как при запуске)
        self.mask = 0xFF
        # Представления банков для шины (read_stack/write_stack → region.read/write)
        self.bank_views = [
            RAMRegion(0x0000, bank_size - 1, data=self.banks[i],
                      name=f"{name}_bank{i}")
            for i in range(num_banks)
        ]

    # =============================================
    # МАСКА / ВЫБОР БАНКА
    # =============================================
    def _bank_for_mask(self, mask):
        """Вернуть индекс банка для маски либо None (перенаправление выключено).

        Нулевые биты маски selects банков: бит N → банк N. Для маски без нулевых
        битов (0xFF) перенаправление выключено. Для масок с несколькими нулевыми
        битами (аппаратно не описано) выбирается младший нулевой бит — соглашение
        симулятора (см. docstring модуля).
        """
        mask &= 0xFF
        for bit in range(8):
            if not (mask & (1 << bit)):
                return bit % self.num_banks
        return None  # маска 0xFF — нет нулевых битов → выключено

    def select_bank_for_mask(self, mask):
        """Публичный выбор банка по маске (для тестов/отладки)."""
        return self._bank_for_mask(mask)

    def set_mask(self, mask):
        """Установить маску явно (без записи в порт)."""
        self.mask = mask & 0xFF

    def get_mask(self):
        return self.mask

    # =============================================
    # МАРШРУТИЗАЦИЯ СТЕКОВЫХ ЦИКЛОВ (опционально подключается к шине)
    # =============================================
    def stack_bank_provider(self, addr, is_write=False):
        """Провайдер для MemoryBus.enable_stack_bank_routing.

        Вернуть Views банка, выбранного маской, либо None (→ основная карта).
        """
        bank = self._bank_for_mask(self.mask)
        if bank is None:
            return None
        return self.bank_views[bank]

    # =============================================
    # IO-ПОРТ 40H
    # =============================================
    def io_write(self, port, value):
        if port == self.base_port:
            self.mask = value & 0xFF

    def io_read(self, port):
        # Чтение порта маски возвращает текущую маску (выбор симулятора;
        # аппаратура — выходной порт, чтение в docs/mpsis.md не описано).
        if port == self.base_port:
            return self.mask & 0xFF
        return 0xFF

    # =============================================
    # ПРЕДЗАПОЛНЕНИЕ / ДОСТУП К БАНКАМ (для тестов и загрузки образа)
    # =============================================
    def load_bank(self, bank, data):
        """Загрузить данные в банк. data: bytes/list/или dict {offset: byte}."""
        if not (0 <= bank < self.num_banks):
            raise IndexError(f"Банк {bank} вне диапазона 0..{self.num_banks - 1}")
        if isinstance(data, dict):
            self.banks[bank] = dict(data)
            # перепривязать представление
            self.bank_views[bank].data = self.banks[bank]
        else:
            seq = list(data)
            self.banks[bank] = {i: b for i, b in enumerate(seq)}
            self.bank_views[bank].data = self.banks[bank]

    def load_bank_file(self, bank, path):
        """Прочитать образ из файла в банк (предзагрузка системы CP/M на квазидиск).

        Файл загружается байт-в-байт с нулевого смещения банка; байты за пределами
        размера банка пропускаются. При OSError банк остаётся пустым (профиль
        загружается без образа — загрузчик найдёт в банке нули).
        """
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except OSError:
            return
        self.load_bank(bank, data[:self.bank_size])

    def load_image_file(self, path):
        """Прочитать образ из файла и разложить его по банкам квазидиска.

        Файл не больше размера банка становится банками 0 и 1 (классическая
        схема: банк 0 — RAM-образ, банк 1 — дубль под WBOOT-регион). Файл больше
        банка (образ квазидиска) разкладывается по драйвер-банкам 1..N: файл-банк i
        грузится в драйвер-банк i+1, потому что штатный BIOS SETTRK мапит дорожки
        0-255 в драйвер-банки 1-4 (маски FD/FB/F7/EF от 0FE); драйвер-банк 0 / маска
        FE при образе 256 КиБ (4 файла-банка) не используется. При OSError банки
        остаются пустыми (профиль загружается без образа).
        """
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except OSError:
            return
        if len(data) <= self.bank_size:
            self.load_bank(0, data)
            self.load_bank(1, data)
        else:
            # Образ квазидиска: файл-банк i -> драйвер-банк i+1 (SETTRK мапит
            # дорожки 0-255 в драйвер-банки 1-4; банк 0 / маска FE не используется).
            n_chunks = (len(data) + self.bank_size - 1) // self.bank_size
            for i in range(n_chunks):
                chunk = data[i * self.bank_size:(i + 1) * self.bank_size]
                if chunk:
                    self.load_bank((i + 1) % self.num_banks, chunk)

    def read_bank(self, bank, addr):
        return self.banks[bank].get(addr & (self.bank_size - 1), 0x00)

    def write_bank(self, bank, addr, value):
        self.banks[bank][addr & (self.bank_size - 1)] = value & 0xFF

    def read_sector(self, bank, sector_offset, size=128):
        """Прочитать сектор (128 Б по умолчанию) из банка по смещению."""
        return [self.read_bank(bank, sector_offset + i) for i in range(size)]

    def write_sector(self, bank, sector_offset, data):
        """Записать сектор (список байт) в банк по смещению."""
        for i, b in enumerate(data):
            self.write_bank(bank, sector_offset + i, b)

    def clear_banks(self):
        """Полная очистка банков (данные квазидиска теряются)."""
        for i in range(self.num_banks):
            self.banks[i] = {}
            self.bank_views[i].data = self.banks[i]

    # =============================================
    # РЕГИСТРАЦИЯ / RESET / СОСТОЯНИЕ
    # =============================================
    def register_to_bus(self, bus):
        """Зарегистрировать порт маски и включить стековую маршрутизацию (opt-in)."""
        super().register_to_bus(bus)
        bus.enable_stack_bank_routing(self.stack_bank_provider)

    def reset(self):
        """Сброс: маска → 0xFF (перенаправление выкл.), банки СОХРАНЯЮТСЯ."""
        self.mask = 0xFF

    def get_state(self):
        return {
            "name": self.name,
            "base_port": self.base_port,
            "num_banks": self.num_banks,
            "bank_size": self.bank_size,
            "mask": self.mask,
            "bank_fill": [len(b) for b in self.banks],
        }