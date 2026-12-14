"""Звукові ефекти через PipeWire: еквалайзер, об'ємний звук, компресор.

Ефекти — це віртуальний вихід «Arctis 9 (ефекти)», який обробляє звук і
передає його навушникам. Його тримає окремий процес `pipewire -c` під
службою systemd користувача, тож ефекти діють і без відкритого вікна.
Служба прив'язана до звукової карти приймача: стартує, коли його
під'єднано, і зупиняється, коли від'єднано.
"""

import hashlib
import urllib.request
import wave
from pathlib import Path

from . import audio
from .presets import BAND_Q, BANDS, headroom_db
from .settings import CONFIG_DIR, DATA_DIR

SINK_NAME = "effect_input.arctis9"
SERVICE = "arctis9-effects.service"
CONFIG_FILE = CONFIG_DIR / "effects.conf"
UNIT_DIR = CONFIG_DIR.parent / "systemd" / "user"

# Імпульсні відгуки DTS Headphone:X із набору HeSuVi (14 каналів, 48 кГц).
HRIR_FILE = DATA_DIR / "dtshx.wav"
HRIR_URL = (
    "https://raw.githubusercontent.com/loteran/Arctis-Sound-Manager/"
    "fe78e51f30063cbd06ba5d8e3689aeb53f6e41e3/src/arctis_sound_manager/hrir_assets/dtshx.wav"
)
HRIR_SHA256 = "3b4a7df85a839ebe189d5115f5de9148bb8520c5a73e71e4a349039824fc274b"
HRIR_CHANNELS = 14

LADSPA_DIRS = (Path("/usr/lib64/ladspa"), Path("/usr/lib/ladspa"))
COMPRESSOR = "sc4_1882.so"
LIMITER = "fast_lookahead_limiter_1913.so"

# Поріг, ступінь стиснення й компенсація гучності для режимів компресора.
DRC = {
    "low": {"threshold": -18, "ratio": 2, "makeup": 5},
    "medium": {"threshold": -24, "ratio": 3, "makeup": 10},
    "high": {"threshold": -30, "ratio": 5, "makeup": 16},
}

# Порядок каналів віртуального виходу 7.1 і канали HRIR (ліве вухо, праве вухо)
# для кожної колонки у форматі HeSuVi; сабвуфер відтворюється як центр.
SURROUND_POSITIONS = ("FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR")
HRIR_MAP = {
    "FL": (0, 1),
    "FR": (8, 7),
    "FC": (6, 13),
    "LFE": (6, 13),
    "RL": (4, 5),
    "RR": (12, 11),
    "SL": (2, 3),
    "SR": (10, 9),
}


class EffectsError(Exception):
    pass


def _ladspa(name):
    return next((d / name for d in LADSPA_DIRS if (d / name).exists()), None)


def drc_available():
    return _ladspa(COMPRESSOR) is not None and _ladspa(LIMITER) is not None


def hrir_ready():
    return HRIR_FILE.exists()


def download_hrir():
    """Завантажує файл HRIR. Блокує, тому викликати не з потоку інтерфейсу."""
    with urllib.request.urlopen(HRIR_URL, timeout=30) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != HRIR_SHA256:
        raise EffectsError("Завантажений файл HRIR пошкоджено")
    HRIR_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = HRIR_FILE.with_suffix(".tmp")
    tmp.write_bytes(data)
    with wave.open(str(tmp)) as wav:
        if wav.getnchannels() != HRIR_CHANNELS:
            raise EffectsError("Файл HRIR має неочікуваний формат")
    tmp.replace(HRIR_FILE)


def gain_controls(gains):
    """Керівні параметри фільтра для заданих підсилень смуг."""
    preamp = 10 ** (-headroom_db(gains) / 20)
    controls = []
    for channel in "LR":
        controls += [(f"eq_{channel}_{i}:Gain", gain) for i, gain in enumerate(gains)]
        controls.append((f"preamp_{channel}:Mult", preamp))
    return controls


def set_gains(node_id, gains):
    """Змінює підсилення смуг у запущеному фільтрі без перезапуску."""
    params = " ".join(f'"{name}" {value:.4f}' for name, value in gain_controls(gains))
    return audio.run("pw-cli", "set-param", str(node_id), "Props", f"{{ params = [ {params} ] }}") is not None


def build_config(target, gains, hrir=None, drc="off"):
    """Текст конфігурації клієнта PipeWire з ланцюжком ефектів."""
    nodes, links, tails = [], [], {}
    if hrir:
        for position in SURROUND_POSITIONS:
            nodes.append(f"{{ type = builtin label = copy name = in_{position} }}")
            for ear, hrir_channel in zip("LR", HRIR_MAP[position]):
                nodes.append(
                    f"{{ type = builtin label = convolver name = hrir_{position}_{ear}"
                    f' config = {{ filename = "{hrir}" channel = {hrir_channel} }} }}'
                )
                links.append((f"in_{position}:Out", f"hrir_{position}_{ear}:In"))
        for ear in "LR":
            nodes.append(f"{{ type = builtin label = mixer name = mix_{ear} }}")
            for i, position in enumerate(SURROUND_POSITIONS, 1):
                links.append((f"hrir_{position}_{ear}:Out", f"mix_{ear}:In {i}"))
            tails[ear] = f"mix_{ear}:Out"
        inputs = [f"in_{position}:In" for position in SURROUND_POSITIONS]
        positions = SURROUND_POSITIONS
    else:
        inputs = ["eq_L_0:In", "eq_R_0:In"]
        positions = ("FL", "FR")

    controls = dict(gain_controls(gains))
    for channel in "LR":
        for i, freq in enumerate(BANDS):
            name = f"eq_{channel}_{i}"
            gain = controls[f"{name}:Gain"]
            nodes.append(
                f"{{ type = builtin label = bq_peaking name = {name}"
                f' control = {{ "Freq" = {freq} "Q" = {BAND_Q} "Gain" = {gain} }} }}'
            )
            if channel in tails:
                links.append((tails[channel], f"{name}:In"))
            tails[channel] = f"{name}:Out"
        mult = controls[f"preamp_{channel}:Mult"]
        nodes.append(
            f"{{ type = builtin label = linear name = preamp_{channel}"
            f' control = {{ "Mult" = {mult:.4f} "Add" = 0.0 }} }}'
        )
        links.append((tails[channel], f"preamp_{channel}:In"))
        tails[channel] = f"preamp_{channel}:Out"

    if drc in DRC:
        mode = DRC[drc]
        nodes.append(
            f'{{ type = ladspa name = comp plugin = "{_ladspa(COMPRESSOR)}" label = sc4 control = {{'
            f' "RMS/peak" = 0.5 "Attack time (ms)" = 10 "Release time (ms)" = 250'
            f' "Threshold level (dB)" = {mode["threshold"]} "Ratio (1:n)" = {mode["ratio"]}'
            f' "Knee radius (dB)" = 6 "Makeup gain (dB)" = {mode["makeup"]} }} }}'
        )
        # Компенсація гучності підсилює й піки, які компресор не встиг стиснути.
        nodes.append(
            f'{{ type = ladspa name = limit plugin = "{_ladspa(LIMITER)}" label = fastLookaheadLimiter'
            f' control = {{ "Input gain (dB)" = 0 "Limit (dB)" = -0.5 "Release time (s)" = 0.1 }} }}'
        )
        links += [
            (tails["L"], "comp:Left input"),
            (tails["R"], "comp:Right input"),
            ("comp:Left output", "limit:Input 1"),
            ("comp:Right output", "limit:Input 2"),
        ]
        tails = {"L": "limit:Output 1", "R": "limit:Output 2"}

    indent = "\n                    "
    return f"""# Створено програмою arctis9; зміни буде перезаписано.
context.properties = {{
    log.level = 0
}}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-filter-chain
        args = {{
            node.description = "Arctis 9 (ефекти)"
            media.name       = "Arctis 9 (ефекти)"
            filter.graph = {{
                nodes = [{indent}{indent.join(nodes)}
                ]
                links = [{indent}{indent.join(f'{{ output = "{o}" input = "{i}" }}' for o, i in links)}
                ]
                inputs  = [ {" ".join(f'"{port}"' for port in inputs)} ]
                outputs = [ "{tails["L"]}" "{tails["R"]}" ]
            }}
            capture.props = {{
                node.name      = "{SINK_NAME}"
                media.class    = Audio/Sink
                audio.channels = {len(positions)}
                audio.position = [ {" ".join(positions)} ]
            }}
            playback.props = {{
                node.name          = "effect_output.arctis9"
                node.passive       = true
                node.dont-fallback = true
                target.object      = "{target}"
                audio.channels     = 2
                audio.position     = [ FL FR ]
            }}
        }}
    }}
]
"""


def _sound_device_unit():
    """Назва systemd-пристрою звукової карти приймача."""
    card = next(iter(sorted(Path("/dev/snd/by-id").glob("usb-SteelSeries_SteelSeries_Arctis_9*"))), None)
    unit = card and audio.run("systemd-escape", "--path", "--suffix=device", str(card))
    if not unit:
        raise EffectsError("Звукову карту Arctis 9 не знайдено")
    return unit.strip()


def _unit_text(device, target):
    script = CONFIG_DIR / "wait-for-sink.sh"
    return f"""[Unit]
Description=Звукові ефекти Arctis 9
After=pipewire.service pipewire-session-manager.service {device}
BindsTo={device}
PartOf=pipewire.service

[Service]
ExecStartPre=/bin/sh "{script}" "{target}"
ExecStart=/usr/bin/pipewire -c "{str(CONFIG_FILE).replace("%", "%%")}"
Restart=on-failure
RestartSec=1
Slice=session.slice

[Install]
WantedBy={device}
"""


WAIT_SCRIPT = """#!/bin/sh
# Чекає, доки PipeWire створить вузол звукової карти: без нього ланцюжок
# ефектів не має до чого приєднатися.
target="$1"
i=0
while [ "$i" -lt 40 ]; do
    if /usr/bin/pw-cli list-objects Node 2>/dev/null | /usr/bin/grep -qF "node.name = \\"$target\\""; then
        exit 0
    fi
    i=$((i + 1))
    /usr/bin/sleep 0.25
done
exit 1
"""


def _systemctl(*args):
    return audio.run("systemctl", "--user", *args, timeout=20) is not None


def write_config(settings):
    """Записує конфігурацію ланцюжка; служба прочитає її під час наступного запуску."""
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(
        build_config(
            settings.effects_target,
            settings.eq_gains,
            HRIR_FILE if settings.surround else None,
            settings.drc,
        ),
        encoding="utf-8",
    )


def start(settings, graph):
    """Записує конфігурацію й (пере)запускає службу ефектів."""
    if graph.hw_sink is None:
        raise EffectsError("Звуковий вихід Arctis 9 не знайдено")
    if settings.surround and not hrir_ready():
        raise EffectsError("Немає файлу HRIR для об'ємного звуку")
    if settings.drc != "off" and not drc_available():
        raise EffectsError("Не встановлено пакунок ladspa-swh-plugins")

    settings.effects_target = graph.hw_sink
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    script = CONFIG_DIR / "wait-for-sink.sh"
    if not script.exists() or script.read_text(encoding="utf-8") != WAIT_SCRIPT:
        script.write_text(WAIT_SCRIPT, encoding="utf-8")
        script.chmod(0o755)
    unit = _unit_text(_sound_device_unit(), graph.hw_sink)
    write_config(settings)
    unit_file = UNIT_DIR / SERVICE
    if not unit_file.exists() or unit_file.read_text(encoding="utf-8") != unit:
        UNIT_DIR.mkdir(parents=True, exist_ok=True)
        unit_file.write_text(unit, encoding="utf-8")
        _systemctl("daemon-reload")
    if not (_systemctl("reenable", SERVICE) and _systemctl("restart", SERVICE)):
        raise EffectsError("Не вдалося запустити службу ефектів")


def active():
    return audio.run("systemctl", "--user", "is-active", SERVICE, timeout=5) is not None


def adopt_default(graph):
    """Робить вихід з ефектами типовим, якщо звук зараз іде на навушники напряму."""
    node = graph.nodes.get(SINK_NAME)
    if node is not None and graph.default_sink == graph.hw_sink:
        audio.set_default(node)


def stop(graph):
    """Зупиняє службу ефектів і повертає звук на навушники напряму."""
    hw = graph.nodes.get(graph.hw_sink)
    if hw is not None and SINK_NAME in (graph.default_sink, graph.configured_sink):
        audio.set_default(hw)
    if (UNIT_DIR / SERVICE).exists():
        _systemctl("disable", "--now", SERVICE)
