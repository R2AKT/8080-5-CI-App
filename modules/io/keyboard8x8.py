"""
Клавиатурная матрица 8×8 для Радио-86РК / Микро-80.
Подключается к 8255 как внешний модуль.
Не изменяет сам 8255.

Принцип работы:
- 8255 записывает номер строки в выходной порт (обычно Port A)
- Клавиатура возвращает состояние столбцов через входной порт (обычно Port B)
- Нажатая клавиша замыкает строку на столбец → бит столбца = 0

Кодировка: KOI-7, набор 2.
"""


# Раскладка Радио-86РК (набор 1 / набор 2)
# Формат: (строка, столбец): (символ_набор1, символ_набор2)
from collections import deque  # очередь нажатых клавиш (FIFO) для виджета

RADIO86RK_KEYMAP = {
    # Строка 0: цифры и знаки
    (0, 0): ('1', '!'),
    (0, 1): ('2', '"'),
    (0, 2): ('3', '#'),
    (0, 3): ('4', '$'),
    (0, 4): ('5', '%'),
    (0, 5): ('6', '&'),
    (0, 6): ('7', "'"),
    (0, 7): ('8', '*'),
    # Строка 1: цифры и управление
    (1, 0): ('9', '('),
    (1, 1): ('0', ')'),
    (1, 2): ('-', '_'),
    (1, 3): ('=', '+'),
    (1, 4): ('\b', '\b'),     # БК (забой)
    (1, 5): ('\t', '\t'),     # ТАБ
    (1, 6): ('\r', '\r'),     # ВК (возврат каретки)
    (1, 7): (' ', ' '),       # СБР / ПРОБЕЛ
    # Строка 2: Й Ц У К Е Н Г Ш
    (2, 0): ('J', 'j'),       # Й
    (2, 1): ('C', 'c'),       # Ц
    (2, 2): ('U', 'u'),       # У
    (2, 3): ('K', 'k'),       # К
    (2, 4): ('E', 'e'),       # Е
    (2, 5): ('N', 'n'),       # Н
    (2, 6): ('G', 'g'),       # Г
    (2, 7): ('W', 'w'),       # Ш
    # Строка 3: Щ З Х Ъ Ф Ы В А
    (3, 0): ('Q', 'q'),       # Щ
    (3, 1): ('Z', 'z'),       # З
    (3, 2): ('[', '{'),       # Х
    (3, 3): (']', '}'),       # Ъ
    (3, 4): ('F', 'f'),       # Ф
    (3, 5): ('Y', 'y'),       # Ы
    (3, 6): ('V', 'v'),       # В
    (3, 7): ('A', 'a'),       # А
    # Строка 4: П Р О Л Д Ж Э АР2
    (4, 0): ('P', 'p'),       # П
    (4, 1): ('R', 'r'),       # Р
    (4, 2): ('O', 'o'),       # О
    (4, 3): ('L', 'l'),       # Л
    (4, 4): ('D', 'd'),       # Д
    (4, 5): (';', ':'),       # Ж
    (4, 6): ('"', '~'),       # Э
    (4, 7): ('^', '^'),       # АР2 (аналог Shift)
    # Строка 5: Я Ч С М И Т Ь ПС
    (5, 0): ('X', 'x'),       # Я
    (5, 1): ('T', 't'),       # Ч  (конфликт с (4,5), корректировать!)
    (5, 2): ('S', 's'),       # С
    (5, 3): ('M', 'm'),       # М
    (5, 4): ('I', 'i'),       # И
    (5, 5): ('H', 'h'),       # Т  (конфликт, корректировать!)
    (5, 6): ('B', 'b'),       # Ь
    (5, 7): (' ', ' '),       # ПС (пробел)
    # Строка 6: стрелки
    (6, 0): ('\x1b', '\x1b'), # ← (ESC)
    (6, 1): ('\x1c', '\x1c'), # →
    (6, 2): ('\x1d', '\x1d'), # ↑
    (6, 3): ('\x1e', '\x1e'), # ↓
    (6, 4): (' ', ' '),       # ПРОБЕЛ
    (6, 5): (' ', ' '),
    (6, 6): (' ', ' '),
    (6, 7): (' ', ' '),
    # Строка 7: специальные
    (7, 0): (' ', ' '),
    (7, 1): (' ', ' '),
    (7, 2): (' ', ' '),
    (7, 3): (' ', ' '),
    (7, 4): (' ', ' '),
    (7, 5): (' ', ' '),
    (7, 6): (' ', ' '),
    (7, 7): (' ', ' '),
}


class Keyboard8x8:
    """Клавиатурная матрица 8×8.
    
    Подключается к портам 8255:
    - Выходной порт (обычно A) — выбор строки (биты 0-2)
    - Входной порт (обычно B) — чтение столбцов (биты 0-7)
    
    Активный уровень: нажатая клавиша = 0 (низкий уровень).
    """
    
    def __init__(self, name="Keyboard 8x8"):
        self.name = name
        self.base_port = -1  # Виртуальное устройство, не занимает порты IO
        # Матрица 8×8: [строка][столбец] = нажата ли клавиша
        self.matrix = [[False] * 8 for _ in range(8)]
        # Текущая выбранная строка (устанавливается через выходной порт)
        self.current_row = 0
        # Выбранные строки (список) для объединения столбцов.
        # По умолчанию — все строки (пока CPU не выбрал конкретную).
        self._selected_rows = list(range(8))
        # Раскладка
        self.keymap = dict(RADIO86RK_KEYMAP)
        # Состояние АР2 (аналог Shift)
        self.shift_active = False
        # Ссылка на 8255
        self._ppi = None
        self._output_port = 0  # Порт выбора строки
        self._input_port = 1   # Порт чтения столбцов
        # Очередь нажатых клавиш (FIFO) — источник истины о порядке нажатий.
        # Виджет подаёт гостю головку очереди (её столбец в выбранной строке),
        # а не мгновенное состояние матрицы: нажатия между сканами гостя не теряются.
        self._key_queue = deque()   # ожидающие нажатия (row, col), FIFO
        self._queue_max = 256       # ограниченный размер очереди (защита от переполнения)
    
    def connect_to_ppi(self, ppi, output_port=0, input_port=1):
        """Подключить клавиатуру к 8255.
        
        После подключения клавиатура:
        - Следит за записями в выходной порт (выбор строки)
        - Подаёт данные столбцов на входной порт
        """
        self._ppi = ppi
        self._output_port = output_port
        self._input_port = input_port
        
        # Подключаем callback на изменение выходного порта
        original_callback = ppi.on_port_change
        
        def on_port_change(port_num, value):
            if port_num == self._output_port:
                # Изменился выбор строки. Поддержка двух соглашений:
                #  - active-low one-hot (Микро-80 монитор: FE,FD,FB,F7,EF,DF,BF,7F
                #    -> строки 0..7; бит N = 0 выбирает строку N);
                #  - 0x00 -> все строки (статус «любая клавиша», GetKeyboardStatus).
                self._selected_rows = self._decode_selected_rows(value)
                self.current_row = self._selected_rows[0]
                self._update_input_port()
                # Клавиша «доставлена», когда гость выбрал конкретную строку
                # головки (one-hot выбор = сканирование, вернёт символ). Выбор
                # «все строки» (0x00, GetKeyboardStatus) — только статус, без
                # расхода. Так нажатия во время задержек гостя не теряются, а
                # каждая клавиша даётся ровно один раз (без повторного эха).
                if self._key_queue and len(self._selected_rows) == 1:
                    if self._selected_rows[0] == self._key_queue[0][0]:
                        self._key_queue.popleft()
            if original_callback:
                original_callback(port_num, value)
        
        ppi.on_port_change = on_port_change
        # Первоначальное обновление
        self._update_input_port()
    
    def _decode_selected_rows(self, value):
        """Декодировать выбор строк из значения выходного порта.

        Активный уровень — низкий: бит N = 0 выбирает строку N (one-hot).
        value == 0x00 (все биты нулевые) -> выбраны все строки (статус любой
        клавиши). value == 0xFF (нет нулевых бит) -> допустимое соглашение
        «все строки». Возвращает список индексов строк 0..7.
        """
        rows = [r for r in range(8) if not (value >> r) & 1]
        if not rows:            # 0xFF: нет явного выбора -> все строки
            rows = list(range(8))
        return rows

    def _update_input_port(self):
        """Обновить данные на входном порте 8255.

        Столбец = 0, если нажата клавиша хотя бы в одной выбранной строке
        (побитовое И результатов scan_row: бит столбца обнуляется, если его
        обнулил хоть один выбранный ряд).
        """
        if self._ppi is None:
            return
        # Очередь нажатий — единственный источник подачи: подаём головку
        # очереди (её столбец), когда её строка выбрана гостем, иначе «пусто».
        # Матрица хранит физическое состояние (get_state/shift), но подача идёт
        # из очереди — каждое нажатие даётся ровно один раз, порядок сохранён.
        if self._key_queue:
            head_row, head_col = self._key_queue[0]
            col_data = (0xFF & ~(1 << head_col)) if head_row in self._selected_rows else 0xFF
        else:
            col_data = 0xFF
        self._ppi.set_external_input(self._input_port, col_data)
    
    def scan_row(self, row):
        """Сканировать строку матрицы.
        
        Возвращает байт: бит=0 — клавиша нажата, бит=1 — отпущена.
        """
        result = 0xFF  # Все отпущены
        for col in range(8):
            if self.matrix[row][col]:
                result &= ~(1 << col)
        return result
    
    def press_key(self, row, col):
        """Нажать клавишу"""
        if 0 <= row < 8 and 0 <= col < 8:
            # Дедуп автоповтора: клавиша уже нажата — не ставим дубль в очередь.
            if not self.matrix[row][col]:
                self.matrix[row][col] = True
                self._enqueue_key(row, col)  # поставить нажатие в очередь (FIFO)
            # АР2 (строка 4, столбец 7)
            if row == 4 and col == 7:
                self.shift_active = True
            self._update_input_port()
    
    def release_key(self, row, col):
        """Отпустить клавишу"""
        if 0 <= row < 8 and 0 <= col < 8:
            # Отпускание снимает только физическое состояние матрицы; клавиша
            # остаётся в очереди, пока гость её не считает (consume-on-detect),
            # поэтому нажатие во время задержки гостя не теряется.
            self.matrix[row][col] = False
            if row == 4 and col == 7:
                self.shift_active = False
            self._update_input_port()
    
    def release_all(self):
        """Отпустить все клавиши"""
        for r in range(8):
            for c in range(8):
                self.matrix[r][c] = False
        self._key_queue.clear()  # очистить очередь нажатий
        self.shift_active = False
        self._update_input_port()
    
    def _enqueue_key(self, row, col):
        """Поставить нажатие в очередь с ограничением размера (FIFO)."""
        self._key_queue.append((row, col))
        if len(self._key_queue) > self._queue_max:
            self._key_queue.popleft()  # переполнение — отбросить самое старое

    def _consume_key(self, row, col):
        """Убрать нажатие из очереди: головку — сразу, иначе первое совпадение."""
        if self._key_queue and self._key_queue[0] == (row, col):
            self._key_queue.popleft()
        elif (row, col) in self._key_queue:
            self._key_queue.remove((row, col))

    def get_char_at(self, row, col):
        """Получить символ по координатам"""
        entry = self.keymap.get((row, col))
        if entry:
            return entry[1] if self.shift_active else entry[0]
        return ' '
    
    def load_layout(self, path):
        """Загрузить раскладку 8×8 из внешнего файла (JSON или TOML).

        Формат JSON: {"name": str, "keys": {"row,col": ["set1", "set2"], ...}}
        Формат TOML: [keys] с ключами "row,col" = ["set1", "set2"].
        set1/set2 — символы набора 1 (без Shift) и набора 2 (со Shift).
        Контрольные символы задаются escape-последовательностями парсера
        (\\b, \\t, \\r, \\u001b) — JSON/TOML декодируют их автоматически.
        Возвращает имя раскладки (str) или None при ошибке.
        """
        import json
        try:
            with open(path, encoding='utf-8') as f:
                raw = f.read()
        except (OSError, UnicodeDecodeError):
            return None
        if path.endswith('.toml'):
            try:
                import tomllib
                data = tomllib.loads(raw)
            except Exception:
                return None
        else:
            try:
                data = json.loads(raw)
            except Exception:
                return None
        if not isinstance(data, dict):
            return None
        keys = data.get('keys', {})
        new_map = {}
        for k, v in keys.items():
            try:
                r_str, c_str = str(k).split(',')
                r, c = int(r_str), int(c_str)
            except (ValueError, AttributeError):
                continue
            if not (0 <= r < 8 and 0 <= c < 8):
                continue
            if isinstance(v, str):
                v = [v, v]
            if not isinstance(v, (list, tuple)) or not v:
                continue
            s1 = str(v[0]) if len(v) > 0 else ' '
            s2 = str(v[1]) if len(v) > 1 else s1
            new_map[(r, c)] = (s1, s2)
        if new_map:
            self.keymap = new_map
            name = data.get('name')
            return name if isinstance(name, str) else None
        return None

    def get_state(self):
        """Состояние для отладки и окна устройства"""
        pressed = []
        for r in range(8):
            for c in range(8):
                if self.matrix[r][c]:
                    char = self.get_char_at(r, c)
                    pressed.append(f"({r},{c})='{char}'")
        return {
            "name": self.name,
            "type": "Keyboard 8x8 (Radio-86RK)",
            "base_port": "-",
            "current_row": self.current_row,
            "queued_keys": len(self._key_queue),
            "shift_active": self.shift_active,
            "pressed_keys": ", ".join(pressed) if pressed else "(нет)",
            "ppi_device": self._ppi.name if self._ppi else "не подключён",
            "output_port": self._output_port,
            "input_port": self._input_port,
        }
