"""Заряд навушників.

Його зчитує драйвер ядра hid-steelseries-arctis і публікує в sysfs,
тому тут не потрібен доступ до USB.
"""

from pathlib import Path
from typing import NamedTuple

POWER_SUPPLY_DIR = Path("/sys/class/power_supply")
BATTERY_GLOB = "steelseries_headset_battery_*"


class Battery(NamedTuple):
    percent: int
    status: str

    @property
    def online(self):
        # Коли навушники вимкнені, драйвер повідомляє стан "Unknown",
        # а відсоток лишається від останнього сеансу.
        return self.status != "Unknown"

    @property
    def charging(self):
        return self.status in ("Charging", "Full")


def read_battery():
    """Повертає стан акумулятора або None, якщо приймач не під'єднано."""
    for path in sorted(POWER_SUPPLY_DIR.glob(BATTERY_GLOB)):
        try:
            percent = int((path / "capacity").read_text())
            status = (path / "status").read_text().strip()
        except (OSError, ValueError):
            continue
        return Battery(percent, status)
    return None


def describe(battery):
    if battery is None:
        return "Приймач не під'єднано"
    if not battery.online:
        return "Навушники вимкнені"
    if battery.status == "Full":
        return "Повністю заряджені"
    if battery.status == "Charging":
        return "Заряджаються"
    return "Працюють від акумулятора"


def icon_name(battery):
    if battery is None or not battery.online:
        return "audio-headphones-symbolic"
    level = battery.percent // 10 * 10
    if not battery.charging:
        suffix = ""
    elif level == 100:
        suffix = "-charged"
    else:
        suffix = "-charging"
    return f"battery-level-{level}{suffix}-symbolic"
