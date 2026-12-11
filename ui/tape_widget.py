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

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QLineEdit, QListWidget, QFileDialog, QFrame,
    QGroupBox, QCheckBox,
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

    def _on_receive(self):
        """Принять данные с ленты и сохранить в папку."""
        fmt = self._current_format()

        # Источник данных: лента (перфоратор устройства) либо последний отправленный образ
        image = None
        if self.device is not None:
            if hasattr(self.device, "decode_punch"):
                punch = self.device.decode_punch()
                if punch:
                    image = punch
        if not image and self._last_sent:
            image = bytes(self._last_sent)
        if not image:
            self._set_status("На ленте нет данных", ok=False)
            return

        try:
            result = fmt.decode(image)
        except Exception as e:  # noqa: BLE001 — показываем краткую ошибку
            self._set_status(f"Ошибка разбора: {e}", ok=False)
            return

        # Имя файла: из потока либо заданное оператором
        name = result.filename or self.ed_recv_name.text().strip()
        if not name:
            name = "received.bin"
        folder = self.ed_folder.text().strip() or os.getcwd()
        out_path = os.path.join(folder, name)
        try:
            with open(out_path, "wb") as f:
                f.write(result.data)
        except OSError as e:
            self._set_status(f"Ошибка записи: {e}", ok=False)
            return

        ck = result.meta.get("checksum_ok")
        ck_txt = ""
        if ck is True:
            ck_txt = ", контрольная сумма верна"
        elif ck is False:
            ck_txt = ", ВНИМАНИЕ: контрольная сумма не сходится"
        self._set_status(
            f"Сохранено: {name} ({len(result.data)} байт){ck_txt}",
            ok=(ck is not False))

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