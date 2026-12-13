# -*- coding: utf-8 -*-
"""Тест виджета «магнитофон» и форматов ленты Микро-80 / Радио-86РК.

Проверяет:
  • контрольные суммы (8-битная Радио-86РК, 16-битная Микро-80);
  • побитовое представление MSB-first;
  • round-trip encode/decode для обоих форматов (с именем в потоке и без);
  • ловлю повреждения данных контрольной суммой;
  • работу виджета (offscreen): смена машины, отправка/приём файла.
"""
import os, sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.io.tape_format import (
    get_format, list_machines, Micro80Format, Radio86Format,
    checksum8, checksum16, bytes_to_bits_msb, bits_to_bytes_msb,
)

PASS = FAIL = 0

def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  \u2705 {name}")
    else:
        FAIL += 1
        print(f"  \u274c {name} {extra}")


def test_checksums():
    print("Контрольные суммы")
    data = bytes(range(256))
    check("checksum8 = сумма mod 256", checksum8(data) == (sum(data) & 0xFF))
    s16 = sum(data) & 0xFFFF
    check("checksum16 = (lo, hi) суммы mod 65536",
          checksum16(data) == (s16 & 0xFF, (s16 >> 8) & 0xFF))
    check("checksum8 пустых = 0", checksum8(b"") == 0)
    check("checksum16 пустых = 0", checksum16(b"") == (0, 0))


def test_bits():
    print("Побитовое представление MSB-first")
    sample = bytes([0x00, 0xFF, 0x55, 0xAA, 0xE6, 0x19])
    bits = bytes_to_bits_msb(sample)
    check("длина бит = 8 * байт", len(bits) == 8 * len(sample))
    check("round-trip биты -> байты", bits_to_bytes_msb(bits) == sample)
    check("0x00 -> 8 нулей", bits[:8] == [0] * 8)
    check("0xFF -> 8 единиц", bits[8:16] == [1] * 8)


def test_micro80():
    print("Формат Микро-80")
    m80 = get_format("micro80")
    check("get_format('micro80') -> Micro80Format", isinstance(m80, Micro80Format))
    data = b"Hello Micro-80 tape!\x00\x01\x02"
    for inc in (False, True):
        img = m80.encode("prog.bin", data, include_filename=inc)
        res = m80.decode(bytes(img))
        check(f"round-trip данных (include_name={inc})", res.data == data)
        check(f"checksum_ok (include_name={inc})", res.meta.get("checksum_ok") is True)
        if inc:
            check("имя в потоке", res.filename == "prog.bin")
        else:
            check("без имени в потоке", res.filename is None)
    check("маркер E6 присутствует в образе", m80.MARKER in bytes(m80.encode("a.bin", b"X")))


def test_radio86():
    print("Формат Радио-86РК")
    r86 = get_format("radio86rk")
    check("get_format('radio86rk') -> Radio86Format", isinstance(r86, Radio86Format))
    data = b"Hello Radio-86RK tape!\x00\x01\x02"
    for inc in (False, True):
        img = r86.encode("prog.bin", data, include_filename=inc)
        res = r86.decode(bytes(img))
        check(f"round-trip данных (include_name={inc})", res.data == data)
        check(f"checksum_ok (include_name={inc})", res.meta.get("checksum_ok") is True)
        if inc:
            check("имя в потоке", res.filename == "prog.bin")
    check("последний байт образа = checksum8(data)",
          bytes(r86.encode("a.bin", data))[-1] == checksum8(data))


def test_formats_differ():
    print("Разные машины -> разные форматы")
    m80, r86 = get_format("micro80"), get_format("radio86rk")
    data = b"same data"
    check("образы разных машин не совпадают",
          bytes(m80.encode("f.bin", data)) != bytes(r86.encode("f.bin", data)))
    check("fuzzy 'Микро-80'", isinstance(get_format("Микро-80"), Micro80Format))
    check("fuzzy 'Радио-86РК'", isinstance(get_format("Радио-86РК"), Radio86Format))
    check("list_machines == 2", len(list_machines()) == 2)


def test_corruption():
    print("Ловля повреждения контрольной суммой")
    r86 = get_format("radio86rk")
    data = b"payload bytes here"
    img = bytearray(r86.encode("f.bin", data, include_filename=False))
    img[-3] ^= 0xFF
    res = r86.decode(bytes(img))
    check("повреждение данных ловится (checksum_ok=False)",
          res.meta.get("checksum_ok") is False)


def test_widget():
    print("Виджет «магнитофон» (offscreen)")
    import tempfile
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt
    app = QApplication.instance() or QApplication([])
    from ui.tape_widget import TapeWidget
    from modules.io.tape import TapePort
    from modules.io.tape_format import get_format

    dev = TapePort()
    w = TapeWidget(dev)
    check("виджет создан", w is not None)
    check("дефолтная машина = micro80", w.cmb_machine.currentData() == "micro80")

    w.cmb_machine.setCurrentIndex(1)
    check("смена машины -> radio86rk", w.cmb_machine.currentData() == "radio86rk")
    check("radio86rk: имя в потоке по умолчанию", w.chk_include_name.isChecked())
    w.cmb_machine.setCurrentIndex(0)
    check("micro80: имя в потоке выключено", not w.chk_include_name.isChecked())

    # Round-trip через устройство (feed_bytes -> capture_reader)
    tmp = tempfile.mkdtemp()
    test_data = b"widget round trip\x00\xff"
    src = os.path.join(tmp, "demo.bin")
    with open(src, "wb") as f:
        f.write(test_data)
    w.ed_folder.setText(tmp)
    w._refresh_files()
    check("список файлов заполнен", w.list_files.count() >= 1)

    w.list_files.setCurrentRow(0)
    w._on_send()
    check("после отправки _last_sent непустой", len(w._last_sent) > 0)
    check("устройство получило биты", len(dev.capture_reader()) > 0)
    sent_image = bytes(get_format("micro80").encode("demo.bin", test_data))
    check("capture_reader == отправленный образ", dev.capture_reader() == sent_image)

    w.ed_recv_name.setText("received.bin")
    w._on_receive()
    recv = os.path.join(tmp, get_format("micro80").decode(bytes(get_format("micro80").encode("demo.bin", test_data))).filename or "received.bin")
    check("принятый файл сохранён", os.path.isfile(recv))
    if os.path.isfile(recv):
        with open(recv, "rb") as f:
            check("содержимое принятого == исходное", f.read() == test_data)

    # Второй прогон на radio86rk (имя не в потоке -> ed_recv_name)
    w.cmb_machine.setCurrentIndex(1)
    w._last_sent = bytearray()
    w.device = TapePort()
    w.chk_include_name.setChecked(False)
    w._on_send()
    check("radio86rk: отправка (_last_sent непустой)", len(w._last_sent) > 0)
    w.ed_recv_name.setText("recv86.bin")
    w._on_receive()
    recv86 = os.path.join(tmp, "recv86.bin")
    check("radio86rk: принятый файл сохранён", os.path.isfile(recv86))
    if os.path.isfile(recv86):
        with open(recv86, "rb") as f:
            check("radio86rk: содержимое == исходное", f.read() == test_data)
    check("статус без ошибки", "Сохранено" in w.lbl_status.text())

    # Безопасная замена, имя из потока, КС и отмена — на реальных файлах.
    import shutil
    from ui.tape_widget import TapeWidget
    from modules.io.tape import TapePort
    from modules.io.tape_format import get_format
    app = QApplication.instance() or QApplication([])
    folder = tempfile.mkdtemp(prefix="i8080-tape-safety-")
    try:
        def receive(machine, payload, filename, folder_name="", replace=True):
            device = TapePort()
            device.feed_bytes(get_format(machine).encode(filename, payload,
                                                        include_filename=True))
            widget = TapeWidget(device)
            idx = widget.cmb_machine.findData(machine)
            if idx >= 0:
                widget.cmb_machine.setCurrentIndex(idx)
            widget.ed_folder.setText(folder_name or folder)
            widget._replace_choice = replace
            widget._on_receive()
            return widget

        clean = receive("micro80", b"clean data", "received.bin")
        with open(os.path.join(folder, "received.bin"), "rb") as f:
            check("чистый приём с устройства", f.read() == b"clean data")
        check("чистый приём отражён в статусе", "Сохранено" in clean.lbl_status.text())
        empty = TapeWidget(TapePort())
        empty.ed_folder.setText(folder)
        empty._on_receive()
        check("пустая лента после отправки не создаёт файл", "нет данных" in empty.lbl_status.text())
        check("пустая лента не подменяется прошлой отправкой", empty._last_sent == bytearray())
        device = TapePort()
        bad = get_format("micro80").encode("bad.bin", b"payload")[:-1] + bytes([get_format("micro80").encode("bad.bin", b"payload")[-1] ^ 1])
        device.feed_bytes(bad)
        bad_widget = TapeWidget(device)
        bad_widget.ed_folder.setText(folder)
        bad_widget._on_receive()
        check("повреждённая КС не сохраняет файл", not os.path.exists(os.path.join(folder, "bad.bin")))
        check("повреждённая КС показана оператору", "контрольная сумма" in bad_widget.lbl_status.text().lower())
        name_widget = receive("radio86rk", b"stream name", "stream-name.bin")
        with open(os.path.join(folder, "stream-name.bin"), "rb") as f:
            check("имя из потока сохраняется", f.read() == b"stream name")
        invalid = receive("micro80", b"safe name", "../outside.bin")
        check("путь из потока сводится к имени в папке", os.path.isfile(os.path.join(folder, "outside.bin")))
        check("путь вне папки не создал каталог", not os.path.exists(os.path.join(folder, "outside")))
        old = os.path.join(folder, "replace.bin")
        with open(old, "wb") as f:
            f.write(b"original")
        canceled = receive("micro80", b"new contents", "replace.bin", replace=False)
        with open(old, "rb") as f:
            check("отмена замены сохраняет исходный файл", f.read() == b"original")
        check("отмена не выдаётся за успешную запись", "отменён" in canceled.lbl_status.text())
        receive("micro80", b"replacement contents", "replace.bin")
        with open(old, "rb") as f:
            check("подтверждённая замена записывает новые данные", f.read() == b"replacement contents")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main():
    test_checksums()
    test_bits()
    test_micro80()
    test_radio86()
    test_formats_differ()
    test_corruption()
    test_widget()
    print("=" * 50)
    print(f"РЕЗУЛЬТАТ: {PASS} пройдено, {FAIL} провалено")
    if FAIL == 0:
        print("\u2705 Все тесты виджета ленты пройдены!")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())