# FarmGuard AI — Deterrent Audio Files

This folder holds animal-specific WAV audio files played through the **5V amplified / USB speaker** connected to the Raspberry Pi 5.

## Quick Start
Generate starter synthesized deterrent tones (growls, high-frequency alarm sweeps, horn blasts, hawk screech, bee buzz) using:

```bash
python scripts/generate_deterrent_sounds.py
```

## Replacing with Real Recordings
For best real-world field effectiveness, replace the generated `.wav` files with real predator growls / field-tested repellent sounds (16-bit PCM WAV recommended, mono or stereo, 22050 Hz or 44100 Hz) using the exact filenames mapped in `pi5/config/config.yaml`:

- `cow_deterrent.wav` — lion/wolf/tiger growl
- `sheep_deterrent.wav` — dog/wolf bark alarm
- `goat_deterrent.wav` — sharp predator bark / siren
- `horse_deterrent.wav` — loud airhorn / metallic clatter
- `dog_deterrent.wav` — high-frequency deterrent sweep
- `bear_deterrent.wav` — deep horn / siren blast
- `elephant_deterrent.wav` — honeybee swarm buzz
- `bird_deterrent.wav` — hawk/eagle screech
- `wild_boar_deterrent.wav` — low predator growl + sharp burst
- `generic_alarm.wav` — fallback two-tone farm security alarm
