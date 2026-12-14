"""Вузли PipeWire: пристрої Arctis 9, гучність, типовий вихід."""

import json
import re
import subprocess
from typing import NamedTuple

HW_SINK_PREFIX = "alsa_output.usb-SteelSeries_SteelSeries_Arctis_9"
HW_SOURCE_PREFIX = "alsa_input.usb-SteelSeries_SteelSeries_Arctis_9"


def run(*cmd, timeout=10):
    """Запускає команду; повертає stdout або None, якщо вона не вдалася."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


class Graph(NamedTuple):
    nodes: dict  # node.name -> id
    default_sink: str | None  # вихід, що діє зараз
    configured_sink: str | None  # вихід, який обрав користувач

    def _find(self, prefix, preferred_suffix):
        names = sorted(n for n in self.nodes if n.startswith(prefix))
        return next((n for n in names if n.endswith(preferred_suffix)), names[0] if names else None)

    @property
    def hw_sink(self):
        return self._find(HW_SINK_PREFIX, ".stereo-game")

    @property
    def mic(self):
        return self._find(HW_SOURCE_PREFIX, ".mono-chat")


def snapshot():
    try:
        objects = json.loads(run("pw-dump") or "[]")
    except ValueError:
        objects = []
    nodes, defaults = {}, {}
    for obj in objects:
        kind = obj.get("type", "")
        if kind.endswith(":Node"):
            name = obj.get("info", {}).get("props", {}).get("node.name")
            if name:
                nodes[name] = obj["id"]
        elif kind.endswith(":Metadata"):
            for entry in obj.get("metadata", []):
                value = entry.get("value")
                if isinstance(value, dict) and "name" in value:
                    defaults[entry.get("key")] = value["name"]
    return Graph(nodes, defaults.get("default.audio.sink"), defaults.get("default.configured.audio.sink"))


def get_volume(node_id):
    """Гучність вузла, 0.0–1.0 (шкала як у системних налаштуваннях), або None."""
    match = re.search(r"Volume:\s*([\d.]+)", run("wpctl", "get-volume", str(node_id)) or "")
    return float(match.group(1)) if match else None


def set_volume(node_id, volume):
    return run("wpctl", "set-volume", str(node_id), f"{volume:.2f}") is not None


def set_default(node_id):
    return run("wpctl", "set-default", str(node_id)) is not None
