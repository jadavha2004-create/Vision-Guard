"""Animal-specific deterrent audio playback for 5V amplified / USB speaker."""

from __future__ import annotations

import logging
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, Optional

from .config import AudioConfig

logger = logging.getLogger(__name__)


class DeterrentAudioPlayer:
    """Plays targeted repellent WAV sounds via remote laptop URL, pygame.mixer, or aplay."""

    def __init__(self, config: AudioConfig, sounds_dir: Path) -> None:
        self.config = config
        self.sounds_dir = sounds_dir
        self.class_sounds: Dict[str, str] = {
            k.lower(): v for k, v in config.class_sounds.items()
        }
        self._remote_url: str = config.remote_url.strip().rstrip("/")
        self._backend: str = "none"
        self._pygame = None
        self._proc: Optional[subprocess.Popen] = None
        self.current_label: Optional[str] = None
        self.is_playing: bool = False

        if self.config.enabled:
            self._init_backend()

    def _init_backend(self) -> None:
        if self._remote_url:
            self._backend = "remote"
            logger.info("Audio backend initialized: remote speaker at %s", self._remote_url)
            return

        try:
            import pygame

            pygame.mixer.init()
            pygame.mixer.music.set_volume(self.config.volume)
            self._pygame = pygame
            self._backend = "pygame"
            logger.info("Audio backend initialized: pygame.mixer (volume=%.2f)", self.config.volume)
            return
        except Exception as exc:
            logger.warning("pygame.mixer unavailable (%s). Checking aplay/paplay fallback...", exc)

        for binary in ("aplay", "paplay"):
            if shutil.which(binary):
                self._backend = binary
                logger.info("Audio backend initialized: %s", binary)
                return

        logger.warning("No audio backend available. Deterrent sounds will be logged only.")
        self._backend = "none"

    def resolve_sound_path(self, animal_label: str) -> Optional[Path]:
        key = animal_label.strip().lower()
        filename = self.class_sounds.get(key) or self.class_sounds.get("default")
        if not filename:
            return None

        candidate = self.sounds_dir / filename
        if candidate.exists():
            return candidate

        fallback_name = self.class_sounds.get("default")
        if fallback_name:
            fallback_path = self.sounds_dir / fallback_name
            if fallback_path.exists():
                logger.warning(
                    "Sound '%s' missing for '%s'; falling back to '%s'.",
                    filename,
                    key,
                    fallback_name,
                )
                return fallback_path

        logger.warning("No WAV sound file found for '%s' in %s", key, self.sounds_dir)
        return None

    def play_for_animal(self, animal_label: str) -> bool:
        """Start (or switch to) the deterrent audio mapped to the detected animal."""
        label = animal_label.strip().lower()
        if not self.config.enabled:
            logger.info("[AUDIO DISABLED] Would play deterrent for '%s'", label)
            return False

        # Avoid restarting the exact same track if it is already playing
        if self.is_playing and self.current_label == label:
            return True

        self.stop()

        if self._backend == "remote":
            loop_val = "1" if self.config.loop else "0"
            qs = urllib.parse.urlencode({"animal": label, "loop": loop_val})
            url = f"{self._remote_url}/play?{qs}"
            try:
                req = urllib.request.Request(url, method="POST")
                with urllib.request.urlopen(req, timeout=2.0):
                    pass
                logger.info("Remote speaker PLAYING '%s' via %s", label.upper(), self._remote_url)
                self.current_label = label
                self.is_playing = True
                return True
            except Exception as exc:
                logger.error("Remote audio request failed (%s): %s", url, exc)
                return False

        sound_path = self.resolve_sound_path(label)
        if sound_path is None:
            return False

        logger.info("Playing deterrent audio for '%s': %s", label.upper(), sound_path.name)

        if self._backend == "pygame" and self._pygame is not None:
            try:
                loops = -1 if self.config.loop else 0
                self._pygame.mixer.music.load(str(sound_path))
                self._pygame.mixer.music.set_volume(self.config.volume)
                self._pygame.mixer.music.play(loops=loops)
                self.current_label = label
                self.is_playing = True
                return True
            except Exception as exc:
                logger.error("pygame failed to play '%s': %s", sound_path, exc)
                return False

        if self._backend in ("aplay", "paplay"):
            try:
                self._proc = subprocess.Popen(
                    [self._backend, str(sound_path)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.current_label = label
                self.is_playing = True
                return True
            except Exception as exc:
                logger.error("%s failed to play '%s': %s", self._backend, sound_path, exc)
                return False

        # Log-only fallback
        self.current_label = label
        self.is_playing = True
        return True

    def stop(self) -> None:
        if not self.is_playing and self._proc is None:
            return

        if self._backend == "remote" and self._remote_url:
            try:
                req = urllib.request.Request(f"{self._remote_url}/stop", method="POST")
                with urllib.request.urlopen(req, timeout=2.0):
                    pass
            except Exception as exc:
                logger.debug("Remote audio stop error: %s", exc)

        if self._backend == "pygame" and self._pygame is not None:
            try:
                self._pygame.mixer.music.stop()
            except Exception:
                pass

        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

        if self.is_playing:
            logger.info("Deterrent audio stopped.")
        self.current_label = None
        self.is_playing = False

    def close(self) -> None:
        self.stop()
        if self._backend == "pygame" and self._pygame is not None:
            try:
                self._pygame.mixer.quit()
            except Exception:
                pass
