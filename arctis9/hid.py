"""Керівний HID-інтерфейс приймача Arctis 9 (/dev/hidrawN).

Команда — це код, нульовий байт і аргументи, доповнені нулями до 31 байта:

    06 00 <рівень>      самопрослуховування (c0 — вимкнено … fd — максимум)
    04 00 <hi> <lo>     таймер автовимкнення в секундах
    90 00               зберегти налаштування в пам'ять навушників
    14 00               прочитати таймер; відповідь — два байти секунд
    20                  прочитати стан; відповідь починається з aa

Стан сам запитує драйвер ядра кожні три секунди, і відповіді видно тут,
тому програма їх лише слухає. Відповідь на 14 драйвер помилково сприймає
як «навушники вимкнені» аж до свого наступного опитування, тож таймер
варто запитувати рідко й безпосередньо перед цим опитуванням.
"""

import os
import time
from pathlib import Path

HID_ID = "0003:00001038:000012C2"
SIDETONE = {"off": 0xC0, "low": 0xD5, "medium": 0xE8, "high": 0xFD}
AUTO_OFF_MAX_MINUTES = 90

_PACKET_SIZE = 31
_COMMAND_GAP = 0.02  # мінімальна пауза між командами, якої дотримується GG
_STATUS_READY = 0xAA
_STATUS_NONE = 0x55
_LINK_UP = 0x01


def find_hidraw(sysfs=Path("/sys/class/hidraw")):
    """Шлях до hidraw-вузла керівного інтерфейсу або None."""
    for dev in sorted(sysfs.glob("hidraw*")):
        try:
            uevent = (dev / "device" / "uevent").read_text()
        except OSError:
            continue
        props = dict(line.split("=", 1) for line in uevent.splitlines() if "=" in line)
        if props.get("HID_ID") == HID_ID and props.get("HID_PHYS", "").endswith("/input0"):
            return Path("/dev") / dev.name
    return None


class Receiver:
    def __init__(self, fd):
        self.fd = fd
        self.online = None
        self.auto_off = None  # хвилини; None — ще не прочитано
        self._sidetone = None
        self._awaiting_auto_off = False

    @classmethod
    def open(cls, path):
        return cls(os.open(path, os.O_RDWR | os.O_NONBLOCK))

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    @property
    def sidetone(self):
        """Найближчий іменований рівень самопрослуховування або None."""
        if self._sidetone is None:
            return None
        return min(SIDETONE, key=lambda name: abs(SIDETONE[name] - self._sidetone))

    def read(self):
        """Обробляє кадри, що надійшли. Повертає True, якщо серед них був кадр стану.

        Кидає OSError, якщо приймач від'єднано.
        """
        got_status = False
        while True:
            try:
                data = os.read(self.fd, 64)
            except BlockingIOError:
                return got_status
            if not data:
                raise OSError("hidraw closed")
            got_status |= self._parse(data)

    def _parse(self, data):
        if data[0] in (_STATUS_READY, _STATUS_NONE):
            # Відповідь на запит таймера приходить одразу; якщо вже надійшов
            # наступний стан, її було втрачено.
            self._awaiting_auto_off = False
            self.online = data[0] == _STATUS_READY and len(data) > 8 and data[1] == _LINK_UP
            if self.online:
                self._sidetone = data[8]
            return True
        if self._awaiting_auto_off and len(data) >= 2:
            self._awaiting_auto_off = False
            self.auto_off = round((data[0] << 8 | data[1]) / 60)
        return False

    def _send(self, *payload):
        os.write(self.fd, bytes((0, *payload)) + bytes(_PACKET_SIZE - len(payload)))

    def _send_and_save(self, *payload):
        self._send(*payload)
        time.sleep(_COMMAND_GAP)
        self._send(0x90, 0x00)

    def set_sidetone(self, level):
        self._send_and_save(0x06, 0x00, SIDETONE[level])
        self._sidetone = SIDETONE[level]

    def set_auto_off(self, minutes):
        if not 0 <= minutes <= AUTO_OFF_MAX_MINUTES:
            raise ValueError(minutes)
        seconds = minutes * 60
        self._send_and_save(0x04, 0x00, seconds >> 8, seconds & 0xFF)
        self.auto_off = minutes

    def request_auto_off(self):
        self._send(0x14, 0x00)
        self._awaiting_auto_off = True
