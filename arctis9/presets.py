"""Смуги та готові пресети еквалайзера."""

import cmath
import math

BANDS = (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)
BAND_Q = 1.414
GAIN_MIN = -12.0
GAIN_MAX = 12.0
GAIN_STEP = 0.5

FLAT = (0.0,) * len(BANDS)

# Flat, Bass Boost, Focus і Smiley — криві самої SteelSeries GG.
# Music та Immersion у GG для Arctis 9 немає; це наближення пресетів
# Sonar «Music: Punchy» і «Movie: Immersion» до десяти смуг.
PRESETS = {
    "Flat": FLAT,
    "Bass Boost": (3.5, 5.5, 4.0, 1.0, -1.5, -1.5, -1.0, -1.0, -1.0, -1.0),
    "Focus": (-5.0, -3.5, -1.0, -3.5, -2.5, 4.0, 6.0, 3.5, -3.5, 0.0),
    "Smiley": (3.0, 3.5, 1.5, -1.5, -4.0, -4.0, -2.5, 1.5, 3.0, 4.0),
    "Music": (1.5, 5.0, 1.5, -2.0, -1.5, 0.0, 0.0, 1.0, 4.5, 3.5),
    "Immersion": (2.0, 4.0, 3.5, 0.0, -2.5, -1.0, 0.0, 2.0, 4.0, 3.5),
}


def band_label(freq):
    return f"{freq // 1000}k" if freq >= 1000 else str(freq)


def clamp_gain(gain):
    gain = round(float(gain) / GAIN_STEP) * GAIN_STEP
    return min(GAIN_MAX, max(GAIN_MIN, gain))


def _peaking_db(freq, gain, at, rate):
    """Підсилення пікового фільтра (формула RBJ, як у PipeWire) на частоті at."""
    w0 = 2 * math.pi * freq / rate
    a = 10 ** (gain / 40)
    alpha = math.sin(w0) / (2 * BAND_Q)
    cos = math.cos(w0)
    z = cmath.exp(-2j * math.pi * at / rate)
    num = (1 + alpha * a) - 2 * cos * z + (1 - alpha * a) * z * z
    den = (1 + alpha / a) - 2 * cos * z + (1 - alpha / a) * z * z
    return 20 * math.log10(abs(num / den))


def response_db(gains, at, rate=48000):
    """Сумарне підсилення еквалайзера на частоті at, дБ."""
    return sum(_peaking_db(f, g, at, rate) for f, g in zip(BANDS, gains) if g)


def headroom_db(gains):
    """На скільки дБ треба притишити сигнал, щоб еквалайзер не спричинив кліпінгу.

    Сусідні підняті смуги додаються, тому беремо максимум реальної АЧХ,
    а не найбільший повзунок.
    """
    points = (20 * 1000 ** (i / 119) for i in range(120))
    return max(0.0, max(response_db(gains, f) for f in points))
