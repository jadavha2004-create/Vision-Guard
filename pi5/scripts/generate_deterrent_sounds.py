#!/usr/bin/env python3
"""Generate starter WAV deterrent audio files for FarmGuard AI (stdlib only).

Replace these synthesized repellent tones with real predator growls or field-tested
WAV recordings in `pi5/sounds/` whenever ready — keep the same filenames or update
`pi5/config/config.yaml`.
"""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path
from typing import Callable

SAMPLE_RATE = 22050
OUT_DIR = Path(__file__).resolve().parent.parent / "sounds"


def write_wav(path: Path, duration_s: float, sample_fn: Callable[[float, int], float]) -> None:
    total_samples = int(SAMPLE_RATE * duration_s)
    fade_samples = int(SAMPLE_RATE * 0.04)
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)  # 16-bit signed PCM
        wf.setframerate(SAMPLE_RATE)

        frames = bytearray()
        for i in range(total_samples):
            t = i / SAMPLE_RATE
            val = max(-1.0, min(1.0, sample_fn(t, i)))
            # Smooth fade-in/out to prevent speaker clicks when looping
            if i < fade_samples:
                val *= i / fade_samples
            elif i >= total_samples - fade_samples:
                val *= (total_samples - i) / fade_samples
            pcm = int(val * 30000)
            frames.extend(struct.pack("<h", pcm))
        wf.writeframes(bytes(frames))


def predator_growl(t: float, _i: int) -> float:
    # Low roaring fundamental with rough growl AM modulation and subtle noise
    base_freq = 72.0 + 18.0 * math.sin(2.0 * math.pi * 0.7 * t)
    mod = 0.55 + 0.45 * math.sin(2.0 * math.pi * 24.0 * t)
    tone = (
        0.55 * math.sin(2.0 * math.pi * base_freq * t)
        + 0.30 * math.sin(2.0 * math.pi * base_freq * 2.01 * t)
        + 0.15 * math.sin(2.0 * math.pi * base_freq * 3.03 * t)
    )
    grit = 0.12 * (random.random() * 2.0 - 1.0)
    envelope = 0.7 + 0.3 * math.sin(2.0 * math.pi * 1.1 * t)
    return envelope * (tone * mod + grit)


def bark_siren(t: float, _i: int) -> float:
    # Pulsed mid-frequency alarm bursts simulating sharp predator bark/deterrent
    cycle = t % 0.65
    if cycle > 0.35:
        return 0.0
    freq = 480.0 - 320.0 * (cycle / 0.35) + 40.0 * math.sin(2.0 * math.pi * 35.0 * t)
    return 0.85 * math.sin(2.0 * math.pi * freq * t)


def high_freq_deterrent(t: float, _i: int) -> float:
    # High-pitched sweeping deterrent tone (audible upper range for standard 5V speakers)
    sweep = 3800.0 + 2200.0 * math.sin(2.0 * math.pi * 3.5 * t)
    pulse = 1.0 if (t % 0.4) < 0.28 else 0.15
    return 0.7 * pulse * math.sin(2.0 * math.pi * sweep * t)


def airhorn_alarm(t: float, _i: int) -> float:
    # Dual-tone loud pulsing horn blast
    pulse = 1.0 if (t % 0.8) < 0.55 else 0.0
    if pulse == 0.0:
        return 0.0
    s1 = math.sin(2.0 * math.pi * 340.0 * t)
    s2 = math.sin(2.0 * math.pi * 415.0 * t)
    s3 = math.sin(2.0 * math.pi * 680.0 * t)
    raw = 0.5 * s1 + 0.4 * s2 + 0.25 * s3
    return max(-0.9, min(0.9, raw * 1.4))


def bee_swarm_buzz(t: float, _i: int) -> float:
    # Classic elephant deterrent pattern: modulated buzzing harmonics
    f = 220.0 + 28.0 * math.sin(2.0 * math.pi * 4.2 * t)
    am = 0.65 + 0.35 * math.sin(2.0 * math.pi * 19.0 * t)
    harm = (
        0.5 * math.sin(2.0 * math.pi * f * t)
        + 0.3 * math.sin(2.0 * math.pi * 2.0 * f * t)
        + 0.2 * math.sin(2.0 * math.pi * 3.0 * f * t)
    )
    return 0.8 * am * harm


def hawk_screech(t: float, _i: int) -> float:
    # Descending sharp screech bursts for bird deterrence
    cycle = t % 1.1
    if cycle > 0.75:
        return 0.0
    freq = 2800.0 - 1100.0 * (cycle / 0.75) + 90.0 * math.sin(2.0 * math.pi * 22.0 * t)
    return 0.75 * math.sin(2.0 * math.pi * freq * t)


def giraffe_deterrent(t: float, _i: int) -> float:
    # Distinct alternating high-sharp alarm whistle + low lion-like roar pulse
    # Clearly different from cow's continuous low growl.
    phase = t % 1.4
    if phase < 0.45:
        # Sharp rising whistle sweep (1100 -> 2400 Hz)
        freq = 1100.0 + 1300.0 * (phase / 0.45)
        return 0.78 * math.sin(2.0 * math.pi * freq * t)
    if phase < 0.60:
        return 0.0
    if phase < 1.15:
        # Rough pulsing roar chord (125 Hz + 190 Hz + noise)
        am = 0.5 + 0.5 * math.sin(2.0 * math.pi * 16.0 * t)
        chord = 0.55 * math.sin(2.0 * math.pi * 125.0 * t) + 0.35 * math.sin(2.0 * math.pi * 190.0 * t)
        noise = 0.16 * (random.random() * 2.0 - 1.0)
        return 0.85 * (chord * am + noise)
    return 0.0


def zebra_deterrent(t: float, _i: int) -> float:
    # Rapid staccato cracking siren bursts simulating predator ambush warning
    cycle = t % 0.35
    if cycle > 0.18:
        return 0.0
    freq = 750.0 + 950.0 * (1.0 - cycle / 0.18)
    crack = 0.20 * (random.random() * 2.0 - 1.0)
    return max(-0.9, min(0.9, 0.75 * math.sin(2.0 * math.pi * freq * t) + crack))


def generic_siren(t: float, _i: int) -> float:
    # Alternating two-tone farm security alarm
    freq = 920.0 if (t % 0.6) < 0.3 else 620.0
    return 0.8 * math.sin(2.0 * math.pi * freq * t)


def main() -> None:
    random.seed(42)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        ("cow_deterrent.wav", 3.0, predator_growl),
        ("sheep_deterrent.wav", 2.6, bark_siren),
        ("goat_deterrent.wav", 2.6, bark_siren),
        ("horse_deterrent.wav", 3.0, airhorn_alarm),
        ("dog_deterrent.wav", 2.8, high_freq_deterrent),
        ("bear_deterrent.wav", 3.2, airhorn_alarm),
        ("elephant_deterrent.wav", 3.0, bee_swarm_buzz),
        ("zebra_deterrent.wav", 2.8, zebra_deterrent),
        ("giraffe_deterrent.wav", 2.8, giraffe_deterrent),
        ("bird_deterrent.wav", 2.2, hawk_screech),
        ("wild_boar_deterrent.wav", 3.0, predator_growl),
        ("generic_alarm.wav", 2.4, generic_siren),
    ]
    for filename, duration, fn in specs:
        out_path = OUT_DIR / filename
        write_wav(out_path, duration, fn)
        print(f"Generated {out_path.name} ({duration:.1f}s)")
    print(f"\nAll {len(specs)} starter deterrent WAV files saved to: {OUT_DIR}")


if __name__ == "__main__":
    main()
