# -*- coding: utf-8 -*-
"""Виджет «магнитофон» — загрузка/выгрузка файлов через ленточное устройство.

Осуществляет обмен между заданной папкой и ленточным устройством (эмулятором
кассетного магнитофона). Поддерживает два формата ленты:

  • Микро-80   — побитовый протокол монитора (маркер E6, 16-битная сумма);
  • Радио-86РК — побайтовый формат с 8-битной аддитивной контрольной суммой.

Пользователь указывает тип микро-ЭВМ, выбирает файл из списка папки для
отправки на ленту и имя файла для сохранения полученных данных (если имя не
передаётся в потоке). Техническая информация не выводится.
"""
import os

from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QLineEdit, QListWidget, QFileDialog, QFrame,
    QGroupBox, QCheckBox, QDialog,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from modules.io.tape_format import get_format, list_machines


class TapeWidget(QWidget):
    """Виджет кассетного магнитофона: папка ⇄ лента."""

    def __init__(self, tape_device=None, parent=None):
        super().__init__(parent)
        self.device = tape_device          # modules.io.tape.TapePort или None
        self._last_sent = bytearray()      # последний отправленный образ (демо-обмен)
        self._folder = ""
        self._replace_choice = None  # None — диалог; True — заменить; False — имя/отмена

        self.setWindowFlags(Qt.Window)
        self.setWindowTitle("Магнитофон — лента")
        self.setMinimumSize(480, 520)
        self._init_ui()
        self._on_machine_changed()

    # ------------------------------------------------------------------ UI
    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        # === Тип микро-ЭВМ ===
        box_machine = QGroupBox("Тип микро-ЭВМ (формат ленты)")
        hb = QHBoxLayout(box_machine)
        self.cmb_machine = QComboBox()
        for key, label in list_machines():
            self.cmb_machine.addItem(label, key)
        self.cmb_machine.currentIndexChanged.connect(self._on_machine_changed)
        hb.addWidget(self.cmb_machine, 1)
        self.lbl_format_hint = QLabel()
        self.lbl_format_hint.setFont(QFont("Segoe UI", 8))
        self.lbl_format_hint.setStyleSheet("color:#888;")
        hb.addWidget(self.lbl_format_hint, 2)
        layout.addWidget(box_machine)

        # === Папка обмена ===
        box_folder = QGroupBox("Папка обмена")
        hf = QHBoxLayout(box_folder)
        self.ed_folder = QLineEdit()
        self.ed_folder.setPlaceholderText("Папка с файлами…")
        btn_browse = QPushButton("…")
        btn_browse.setFixedWidth(32)
        btn_browse.setToolTip("Выбрать папку")
        btn_browse.clicked.connect(self._on_browse_folder)
        hf.addWidget(self.ed_folder, 1)
        hf.addWidget(btn_browse)
        layout.addWidget(box_folder)

        # === Список файлов для отправки ===
        box_files = QGroupBox("Файл для отправки на ленту")
        vf = QVBoxLayout(box_files)
        self.list_files = QListWidget()
        self.list_files.setFont(QFont("Consolas", 9))
        self.list_files.itemDoubleClicked.connect(self._on_send)
        vf.addWidget(self.list_files)
        layout.addWidget(box_files, 1)

        # === Полученные данные: имя файла ===
        box_recv = QGroupBox("Полученные данные")
        hr = QHBoxLayout(box_recv)
        hr.addWidget(QLabel("Имя файла:"))
        self.ed_recv_name = QLineEdit()
        self.ed_recv_name.setPlaceholderText("name.bin (если имя не в потоке)")
        self.chk_include_name = QCheckBox("Имя в потоке")
        self.chk_include_name.setToolTip(
            "Передавать ли имя файла в потоке ленты (формат Радио-86РК — по умолчанию да)")
        hr.addWidget(self.ed_recv_name, 1)
        hr.addWidget(self.chk_include_name)
        layout.addWidget(box_recv)

        # === Кнопки обмена ===
        hb_btn = QHBoxLayout()
        self.btn_send = QPushButton("⬇ Отправить на ленту")
        self.btn_send.setToolTip("Выделить файл из папки и записать его на ленту")
        self.btn_send.clicked.connect(self._on_send)
        self.btn_recv = QPushButton("⬆ Сохранить с ленты")
        self.btn_recv.setToolTip("Принять данные с ленты и сохранить в папку")
        self.btn_recv.clicked.connect(self._on_receive)
        hb_btn.addWidget(self.btn_send, 1)
        hb_btn.addWidget(self.btn_recv, 1)
        layout.addLayout(hb_btn)

        # === Статус (кратко, без технической информации) ===
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        layout.addWidget(sep)
        self.lbl_status = QLabel("Готов")
        self.lbl_status.setFont(QFont("Segoe UI", 9))
        self.lbl_status.setStyleSheet("color:#6a6;")
        layout.addWidget(self.lbl_status)

    # ------------------------------------------------------------- helpers
    def _current_format(self):
        return get_format(self.cmb_machine.currentData())

    def _on_machine_changed(self):
        fmt = self._current_format()
        hints = {
            "micro80": "Микро-80: маркер E6, 16-битная контрольная сумма",
            "radio86rk": "Радио-86РК: 8-битная аддитивная контрольная сумма",
        }
        self.lbl_format_hint.setText(hints.get(fmt.name, ""))
        self.chk_include_name.setChecked(fmt.default_include_filename)

    def _on_browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Выбрать папку обмена",
                                                  self._folder or os.getcwd())
        if folder:
            self._folder = folder
            self.ed_folder.setText(folder)
            self._refresh_files()

    def _refresh_files(self):
        self.list_files.clear()
        folder = self.ed_folder.text().strip()
        if not folder or not os.path.isdir(folder):
            return
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            return
        for name in names:
            full = os.path.join(folder, name)
            if os.path.isfile(full):
                try:
                    size = os.path.getsize(full)
                except OSError:
                    size = 0
                from PySide6.QtWidgets import QListWidgetItem
                it = QListWidgetItem(f"{name}  ({size} байт)")
                it.setData(Qt.UserRole, full)
                self.list_files.addItem(it)

    def _set_status(self, text, ok=True):
        self.lbl_status.setText(text)
        self.lbl_status.setStyleSheet(
            "color:#6a6;" if ok else "color:#c66;")

    # -------------------------------------------------------------- обмен
    def _on_send(self, item=None):
        """Выделить выбранный файл из папки и записать на ленту."""
        if item is None:
            item = self.list_files.currentItem()
        if item is None:
            self._set_status("Выберите файл для отправки", ok=False)
            return
        path = item.data(Qt.UserRole)
        if not path or not os.path.isfile(path):
            self._set_status("Файл не найден", ok=False)
            return
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            self._set_status(f"Ошибка чтения: {e}", ok=False)
            return

        fmt = self._current_format()
        include_name = self.chk_include_name.isChecked()
        image = fmt.encode(os.path.basename(path), data,
                           include_filename=include_name)
        self._last_sent = bytearray(image)

        # Подать образ на ленточное устройство (поток чтения)
        if self.device is not None and hasattr(self.device, "feed_bytes"):
            self.device.feed_bytes(image)

        self._set_status(
            f"Отправлено: {os.path.basename(path)} "
            f"({len(data)} байт → {len(image)} байт ленты)")

    def _safe_name(self, name, fallback="received.bin"):
        """Безопасное имя файла внутри папки обмена; путь не проходит."""
        name = Path(name or "").name.strip()
        if not name or name in (".", "..") or name.startswith("."):
            return fallback
        return name[:120]

    def _ask_replacement(self, path):
        """Спросить замену; при отмене None — файл остаётся нетронутым.

        _replace_choice: True — заменить на месте; False — отменить приём;
        None — спросить диалогом (обычный режим GUI).
        """
        if self._replace_choice is True:
            return path
        if self._replace_choice is False:
            return None
        box = QDialog(self)
        box.setWindowTitle("Замена файла")
        layout = QVBoxLayout(box)
        layout.addWidget(QLabel(
            f"Файл уже существует:\n{path}\nЗаменить его?"))
        buttons = QHBoxLayout()
        yes = QPushButton("Заменить")
        no = QPushButton("Сохранить как…")
        cancel = QPushButton("Отмена")
        for button in (yes, no, cancel):
            buttons.addWidget(button)
        choice = {"path": None, "save_as": False}
        yes.clicked.connect(lambda: (choice.update(path=path), box.accept()))
        no.clicked.connect(lambda: (choice.update(save_as=True), box.accept()))
        cancel.clicked.connect(box.reject)
        layout.addLayout(buttons)
        if box.exec() != QDialog.Accepted:
            return None
        if not choice["save_as"]:
            return choice["path"]
        try:
            return self._choose_output_path(path)
        except OSError as exc:
            self._set_status(f"Не удалось выбрать имя: {exc}", ok=False)
            return None

    def _choose_output_path(self, path):
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Сохранить принятый файл", path, "Данные (*.bin);;Все файлы (*)")
        if not chosen:
            return None
        candidate = Path(chosen)
        if candidate.is_dir():
            raise OSError("указан каталог, а не файл")
        return str(candidate)

    def _on_receive(self):
        """Принять данные с ленты и сохранить в папку, не теряя существующие файлы."""
        fmt = self._current_format()
        image = None
        if self.device is not None and hasattr(self.device, "decode_punch"):
            punch = self.device.decode_punch()
            if punch:
                image = bytes(punch)
        if not image:
            self._set_status("На ленте нет данных", ok=False)
            return

        try:
            result = fmt.decode(image)
        except Exception as exc:
            self._set_status(f"Ошибка разбора: {exc}", ok=False)
            return
        if not result.data:
            self._set_status("Получены пустые данные", ok=False)
            return
        if result.meta.get("checksum_ok") is False:
            self._set_status("Контрольная сумма неверна — файл не сохранён", ok=False)
            return

        name = self._safe_name(result.filename or self.ed_recv_name.text() or "received.bin")
        folder = Path(self.ed_folder.text().strip() or os.getcwd()).resolve()
        if not folder.is_dir():
            self._set_status("Папка обмена недоступна", ok=False)
            return
        out_path = folder / name
        if out_path.exists() and not self._ask_replacement(str(out_path)):
            self._set_status("Приём отменён", ok=True)
            return
        try:
            if out_path.exists():
                resolved = out_path.resolve()
                if not resolved.is_relative_to(folder) or resolved.is_dir():
                    self._set_status("Целевой путь вне папки обмена", ok=False)
                    return
            with out_path.open("wb") as stream:
                stream.write(result.data)
        except OSError as exc:
            self._set_status(f"Ошибка записи: {exc}", ok=False)
            return
        self._set_status(f"Сохранено: {out_path.name} ({len(result.data)} байт)")

    # --------------------------------------------------------------- окно
    def set_always_on_top(self, enabled):
        flags = self.windowFlags()
        flags = (flags | Qt.WindowStaysOnTopHint) if enabled else (flags & ~Qt.WindowStaysOnTopHint)
        self.setWindowFlags(flags)
        self.show()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._folder and self.ed_folder.text().strip():
            self._refresh_files()