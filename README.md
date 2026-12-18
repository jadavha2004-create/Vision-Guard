# FarmGuard AI — Smart Farm Animal Detection & Repellent System

A complete, modular hardware + software architecture for an AI-based farm perimeter protection system using **Raspberry Pi 5**, **ESP32**, **LG VC23GA USB Camera**, **HC-SR501 PIR Sensor**, **YOLO + OpenCV**, **5V Amplified / USB Speaker**, **1-Channel Relay**, and **12V LED Fence Strip**.

---

## Repository Structure

```text
.
├── esp32/
│   ├── platformio.ini                 # Optional PlatformIO config (ESP32 DevKit V1)
│   └── farmguard_esp32/
│       └── farmguard_esp32.ino        # Arduino sketch (PIR debounce, relay control, 60s failsafe)
├── pi5/
│   ├── requirements.txt               # Python dependencies
│   ├── config/
│   │   └── config.yaml                # Single config file for serial, camera, YOLO, audio, timeout
│   ├── farmguard/
│   │   ├── config.py                  # Typed YAML config loader
│   │   ├── serial_link.py             # Auto-detect ESP32 USB serial + simulation mode
│   │   ├── camera.py                  # LG VC23GA V4L2 camera controller (wake/warmup/release)
│   │   ├── detector.py                # Ultralytics YOLO + OpenCV annotator
│   │   ├── audio.py                   # Animal-specific WAV player (pygame + aplay fallback)
│   │   ├── event_logger.py            # CSV event log + capped annotated JPEG snapshots
│   │   ├── state_machine.py           # Complete 01–09 architecture state machine
│   │   └── main.py                    # CLI entry point
│   ├── sounds/                        # Animal-specific deterrent WAV files
│   ├── scripts/
│   │   ├── setup_pi5.sh               # Automated Raspberry Pi 5 installer
│   │   ├── farmguard.service          # systemd auto-start service on boot
│   │   ├── generate_deterrent_sounds.py # Generates starter deterrent WAV files (stdlib only)
│   │   ├── test_camera.py             # LG VC23GA capture test
│   │   ├── test_serial_relay.py       # Interactive ESP32 + PIR + relay bench test
│   │   └── test_audio.py              # Speaker & deterrent sound test
│   └── tests/
│       └── test_state_machine.py      # Unit tests for state machine & 30s timeout logic
├── docs/
│   ├── ARCHITECTURE.md                # Diagrams, state machine, serial protocol
│   ├── WIRING_GUIDE.md                # Pin-by-pin wiring & electrical safety
│   └── CUSTOM_YOLO_TRAINING.md        # Guide to add goat, wild boar, nilgai, monkey, etc.
└── logs/                              # Runtime events.csv & captures/ snapshots
```

---

## Step 1 — Wire Hardware
Follow [docs/WIRING_GUIDE.md](docs/WIRING_GUIDE.md) carefully:
- **HC-SR501 PIR**: `VCC → 5V/VIN`, `GND → GND`, `OUT → GPIO 27` (jumper on `H`, delay pot min).
- **Blue 1-Ch Relay**: `VCC → 5V/VIN`, `GND → GND`, `IN → GPIO 26`.
- **12V LED Fence Strip**: switched through Relay `COM` / `NO` from the Sagem 12V adapter (never wire 12V to ESP32 or Pi 5).
- **LG VC23GA Camera**: plug into Raspberry Pi 5 USB port and **slide open the physical privacy cover**.
- **5V Speaker**: plug into Pi 5 USB (Pi 5 has no built-in 3.5mm jack — use a USB sound adapter if AUX).

---

## Step 2 — Flash the ESP32
### Option A: Arduino IDE
1. Open `esp32/farmguard_esp32/farmguard_esp32.ino`.
2. Select **Board:** `ESP32 Dev Module` (or `DOIT ESP32 DEVKIT V1`).
3. Verify `RELAY_ACTIVE_LOW` matches your blue relay board (`true` for standard optocoupler boards).
4. Click **Upload**.
5. Open Serial Monitor at `115200` baud — you should see `READY` and `INFO:FARMGUARD_ESP32_V1.0`.

### Option B: PlatformIO
```bash
cd esp32
pio run -t upload
pio device monitor -b 115200
```

---

## Step 3 — Set Up the Raspberry Pi 5
Copy this folder to the Raspberry Pi 5 (e.g., `/home/pi/farmguard-ai`), then run:

```bash
chmod +x pi5/scripts/setup_pi5.sh
./pi5/scripts/setup_pi5.sh
```
Log out and log back in (or reboot once) so `dialout`, `video`, and `audio` group permissions apply.

---

## Step 4 — Verify Each Component Independently
```bash
cd pi5
source .venv/bin/activate

# 1. Test LG VC23GA camera capture
python scripts/test_camera.py

# 2. Test ESP32 serial, PIR motion trigger & 12V LED relay
python scripts/test_serial_relay.py --skip-warmup

# 3. Test 5V speaker deterrent sounds
python scripts/test_audio.py --animal all --seconds 1.5
```

---

## Step 5 — Run FarmGuard AI

### Full Live Mode (Pi 5 + ESP32 + LG VC23GA + Speaker + 12V LEDs)
```bash
cd pi5
source .venv/bin/activate
python -m farmguard.main
```

### Useful Demo & Testing Flags
```bash
# Bench demo: skip 30s PIR warmup & shorten reset timeout to 8s
python -m farmguard.main --skip-warmup --timeout 8 --show

# Simulation mode: test on laptop or Pi without ESP32 attached (press 'm' for MOTION)
python -m farmguard.main --simulate --show

# One-shot image detection test
python -m farmguard.main --image path/to/cow.jpg --show
```

### Auto-Start on Boot (Pi 5)
Update the username/paths inside `pi5/scripts/farmguard.service` if your user is not `pi`, then:
```bash
sudo cp pi5/scripts/farmguard.service /etc/systemd/system/farmguard.service
sudo systemctl daemon-reload
sudo systemctl enable --now farmguard.service
sudo journalctl -u farmguard.service -f
```

---

## Running Unit Tests
```bash
cd pi5
python -m unittest discover -s tests -v
```

---

## Quick Troubleshooting
| Symptom | Fix |
|---|---|
| `No ESP32 serial port detected` | Use a USB **data** cable (not charge-only). Check `ls /dev/ttyUSB* /dev/ttyACM*`. |
| `Permission denied` on `/dev/ttyUSB0` | Run `sudo usermod -aG dialout $USER` and reboot. |
| Camera opens black or fails | Slide open the **LG VC23GA privacy cover**; check `v4l2-ctl --list-devices`. |
| Relay LED lights but doesn't click / stuck ON | Check `RELAY_ACTIVE_LOW` in `.ino`; if 3.3V is too weak for your relay, use an NPN transistor or logic shifter. |
| Goat / wild boar not detected | Default `yolov8n.pt` uses COCO classes (`cow`, `sheep`, `horse`, `dog`, `bear`, `elephant`, `bird`). See [docs/CUSTOM_YOLO_TRAINING.md](docs/CUSTOM_YOLO_TRAINING.md). |
| No audio on Raspberry Pi 5 | Pi 5 has no 3.5mm jack — connect a USB speaker or USB-to-3.5mm adapter, and check `aplay -l`. |

---

## Documentation
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Flowcharts, state machine, sequence diagram & serial protocol
- [docs/WIRING_GUIDE.md](docs/WIRING_GUIDE.md) — Pin-by-pin wiring & safety checklist
- [docs/CUSTOM_YOLO_TRAINING.md](docs/CUSTOM_YOLO_TRAINING.md) — Training & swapping custom animal models
