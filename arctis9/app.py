"""Точка входу: вікно налаштувань або текстовий вивід заряду."""

import argparse

from .battery import describe, read_battery


def print_status():
    state = read_battery()
    if state is None or not state.online:
        print(describe(state))
        return 1
    print(f"{state.percent} % — {describe(state).lower()}")
    return 0


def main():
    parser = argparse.ArgumentParser(
        prog="arctis9-settings", description="Керування бездротовими навушниками SteelSeries Arctis 9."
    )
    parser.add_argument(
        "-t",
        "--text",
        action="store_true",
        help="вивести заряд у термінал і завершити роботу",
    )
    args = parser.parse_args()
    if args.text:
        return print_status()
    from . import ui  # GTK потрібен лише для вікна

    return ui.run()
