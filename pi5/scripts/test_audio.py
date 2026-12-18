#!/usr/bin/env python3
"""Test 5V amplified / USB speaker playback for FarmGuard deterrent sounds."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from farmguard.audio import DeterrentAudioPlayer
from farmguard.config import load_config


def main() -> int:
    parser = argparse.ArgumentParser(description="Test deterrent audio playback.")
    parser.add_argument(
        "--animal",
        default="cow",
        help="Animal class to play (e.g. cow, dog, sheep, elephant, bird, or 'all')",
    )
    parser.add_argument("--seconds", type=float, default=2.0, help="Play duration per sound")
    args = parser.parse_args()

    cfg = load_config()
    cfg.audio.loop = False
    player = DeterrentAudioPlayer(cfg.audio, sounds_dir=cfg.audio.resolved_sounds_dir())

    animals = (
        sorted(k for k in cfg.audio.class_sounds.keys() if k != "default")
        if args.animal.lower() == "all"
        else [args.animal.lower()]
    )

    try:
        for animal in animals:
            print(f"Playing deterrent for '{animal}' ({args.seconds:.1f}s)...")
            ok = player.play_for_animal(animal)
            if not ok:
                print(f"  WARNING: Could not play sound for '{animal}'.")
            time.sleep(args.seconds)
            player.stop()
    finally:
        player.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
