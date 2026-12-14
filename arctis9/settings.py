"""Збережені налаштування програми (~/.config/arctis9/settings.json)."""

import json
import os
from pathlib import Path

from .presets import BANDS, FLAT, clamp_gain

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "arctis9"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "arctis9"
SETTINGS_FILE = CONFIG_DIR / "settings.json"

DRC_MODES = ("off", "low", "medium", "high")


def _valid_gains(value):
    if not isinstance(value, list) or len(value) != len(BANDS):
        return None
    try:
        return [clamp_gain(g) for g in value]
    except (TypeError, ValueError):
        return None


class Settings:
    def __init__(self, path=None):
        self.path = path or SETTINGS_FILE
        self.effects_enabled = False
        self.effects_target = None  # назва звукового виходу навушників, куди йде оброблений звук
        self.eq_gains = list(FLAT)
        self.eq_selected = "Flat"  # назва пресета чи профілю; None — незбережені зміни
        self.eq_profiles = {}
        self.surround = False
        self.drc = "off"
        self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self.effects_enabled = data.get("effects_enabled") is True
        self.surround = data.get("surround") is True
        if isinstance(data.get("effects_target"), str):
            self.effects_target = data["effects_target"]
        if data.get("drc") in DRC_MODES:
            self.drc = data["drc"]
        self.eq_gains = _valid_gains(data.get("eq_gains")) or list(FLAT)
        selected = data.get("eq_selected")
        self.eq_selected = selected if isinstance(selected, str) else None
        profiles = data.get("eq_profiles")
        if isinstance(profiles, dict):
            for name, gains in profiles.items():
                gains = _valid_gains(gains)
                if isinstance(name, str) and gains:
                    self.eq_profiles[name] = gains

    def save(self):
        data = {
            "effects_enabled": self.effects_enabled,
            "effects_target": self.effects_target,
            "eq_gains": self.eq_gains,
            "eq_selected": self.eq_selected,
            "eq_profiles": self.eq_profiles,
            "surround": self.surround,
            "drc": self.drc,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
