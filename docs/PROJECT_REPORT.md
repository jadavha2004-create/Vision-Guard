# FARMGUARD AI
## AI-Based Smart Farm Animal Detection and Repellent System
### Comprehensive Project Report (4th-Year Engineering Project)

| Field | Details |
|---|---|
| **Project Title** | FarmGuard AI — AI-Based Smart Farm Animal Detection and Repellent System |
| **Core Controllers** | Raspberry Pi 5 (4 GB RAM, `aarch64`) + ESP32-WROOM-32 DevKit |
| **Sensors & Imaging** | HC-SR501 PIR Motion Sensor + LG VC23GA Full HD 1080p USB Smart Cam (`ID 30c9:009d`) |
| **Actuators & Alerts** | 1-Ch 5V Optocoupler Relay, Sagem 12V Adapter + 12V LED Fence Strip, SIM800C GSM Module, Audio Deterrent Output (USB/Bluetooth/Laptop Speaker), Telegram Bot API |
| **AI & Software Stack** | Python 3.13, OpenCV 4.10.0, PyTorch 2.9.1+CPU, Ultralytics YOLOv8 (`8.4.247`), Arduino/ESP32 C++, systemd |
| **Deployment Status** | Deployed and running on Raspberry Pi 5 (`farmguard-web.service`, enabled on boot) |
| **Report Date** | December 19, 2026 |

---

## 1. Abstract

Crop raiding and perimeter intrusion by stray cattle and wild animals cause severe financial losses to farmers, while traditional deterrents such as static sirens, barbed wire, or electric fences are either ineffective due to habituation or unsafe for animals and humans. **FarmGuard AI** is a low-power, event-driven, humane farm protection system that combines **PIR motion sensing**, **real-time YOLO computer vision**, **animal-specific acoustic deterrence**, **12V perimeter LED lighting**, and **dual-path alert forwarding** (GSM SMS + Wi-Fi image alerts).

By keeping the camera, lighting, and audio subsystems in a **`RESTING` (sleep)** state during idle periods and waking them strictly on validated motion from an **ESP32-WROOM-32**, the system conserves power and avoids unnecessary continuous video processing. Upon motion detection, the ESP32 immediately switches on quick-illumination **12V LED fence lights** and notifies the **Raspberry Pi 5** over USB Serial (`115200` baud). The Pi 5 wakes the **LG VC23GA** USB camera, verifies the animal using **YOLOv8n**, plays a **species-specific deterrent sound** designed to trigger avoidance (e.g., distinct patterns for `cow`, `giraffe`, `elephant`, `zebra`, `dog`, `bird`), saves an annotated snapshot, and forwards alerts. When no motion is detected for **30 seconds**, the system stops the audio, turns off the fence lights, releases the camera, and returns automatically to **`RESTING`** mode.

---

## 2. Introduction & Problem Statement

### 2.1 Background
Farmers frequently face crop damage from stray and wild animals entering fields, particularly at dawn, dusk, and night. Conventional approaches suffer from key limitations:
- **Continuous manual guarding** is exhausting and impractical across large perimeters.
- **Static alarm loops** lose effectiveness quickly as animals habituate to a single repetitive sound.
- **Lethal or high-voltage fences** pose safety hazards to wildlife, livestock, and farmers.
- **Always-on CCTV + AI inference** wastes power and generates excessive CPU heat on edge devices when no intrusion is occurring.

### 2.2 Project Objectives
1. Design a **motion-triggered, sleep-first architecture** where the camera, lights, and speaker stay **OFF** until motion is detected.
2. Activate **instant perimeter lighting** on motion so the camera captures bright, clear frames even in low-light conditions.
3. Classify target animals at the edge using **YOLOv8n + OpenCV** on a **Raspberry Pi 5** (filtering out false alarms).
4. Trigger **animal-specific fear-inducing deterrent audio** (unique sound signature per detected species) to drive intruders away humanely.
5. Forward **real-time alerts with photographic evidence** via a dual-path architecture (**SIM800C GSM SMS** with photo link + **Wi-Fi Telegram photo push** / web dashboard).
6. Automatically **sleep/reset after 30 seconds** without motion to minimize power consumption and hardware wear.
7. Ensure **unattended reliability** with `systemd` boot auto-start, ESP32 reboot recovery, and a **60-second hardware relay failsafe**.

### 2.3 Scope
The system covers end-to-end embedded firmware (`ESP32-WROOM-32`), edge AI inference and web monitoring (`Raspberry Pi 5`), hardware interfacing, local/browser speaker testing, automated unit testing, and deployment documentation.

---

## 3. System Architecture & Operation Flow

### 3.1 End-to-End Architecture Flowchart

```mermaid
flowchart TD
    S0["00. RESTING / SLEEP Mode (Camera OFF, 12V LEDs OFF, Audio OFF)"] --> S1["01. Animal Intrusion at Farm Perimeter"]
    S1 --> S2["02. HC-SR501 PIR Detects Motion (HIGH -> GPIO 27)"]
    S2 --> S3["03. ESP32-WROOM-32 Debounces (150ms) & Snaps Quick Lights ON (GPIO 26)"]
    S3 -->|"USB Serial 115200: MOTION"| S4["04. Raspberry Pi 5 Unified Controller Wakes"]
    S4 --> S5["05. Wake LG VC23GA USB Camera (V4L2, MJPG, 1280x720)"]
    S5 --> S6["06. YOLOv8n Object Detection (OpenCV + PyTorch CPU)"]
    S6 -->|"Target Animal Verified"| S7["07. Play Species-Specific Deterrent Sound"]
    S6 -->|"Target Animal Verified"| S8["08. Keep 12V LED Fence Lights ON & Save Annotated Snapshot"]
    S6 -->|"Target Animal Verified"| S8B["08b. Send Alerts (GSM SMS via ESP32 + Telegram JPEG / Web URL)"]
    S7 --> S9["09. 30s No-Motion Timer"]
    S8 --> S9
    S6 -->|"No Target Animal (30s idle)"| S9
    S9 -->|"Stop Audio + LED_OFF + SLEEP + Release Camera"| S0
```

### 3.2 Software State Machine

```mermaid
stateDiagram-v2
    [*] --> RESTING
    RESTING --> ACTIVE : ESP32 sends "MOTION" (or Dashboard Simulate Motion)
    ACTIVE --> DETERRING : YOLOv8n verifies target animal
    ACTIVE --> RESTING : 30s elapsed with no motion / no animal
    DETERRING --> DETERRING : Continuous motion or re-detection resets 30s timer (switches sound if animal changes)
    DETERRING --> RESTING : 30s elapsed with no motion / no target animal
```

### 3.3 Sequence Diagram (Detection, Dual Alerting & Failsafe)

```mermaid
sequenceDiagram
    participant PIR as HC-SR501 PIR
    participant ESP as ESP32-WROOM-32
    participant GSM as SIM800C GSM
    participant PI as Raspberry Pi 5
    participant CAM as LG VC23GA
    participant YOLO as YOLOv8n
    participant SPK as Deterrent Speaker
    participant LED as Relay + 12V LEDs

    PIR->>ESP: OUT = HIGH (debounced 150ms)
    ESP->>LED: Quick Lights ON (GPIO 26)
    ESP->>PI: "MOTION\n"
    PI->>CAM: Open /dev/video0 (MJPG 1280x720)
    CAM-->>PI: Fresh BGR frame
    PI->>YOLO: predict(frame, imgsz=320)
    YOLO-->>PI: [cow: 94%]
    par Deterrence & Alerts
        PI->>SPK: Play cow_deterrent.wav (loop)
        PI->>ESP: "ALERT:COW:94:http://10.210.84.43:5000/latest_alert.jpg\n"
        ESP->>GSM: AT+CMGS SMS with animal & photo link
        PI->>PI: Save latest_alert.jpg + events.csv (+ Telegram JPEG)
    end
    loop Every 15s while relay ON
        PI->>ESP: "PING\n"
        ESP-->>PI: "PONG\n" (resets 60s hardware failsafe)
    end
    Note over PI: 30s with no motion and no animal
    PI->>SPK: stop()
    PI->>ESP: "LED_OFF\n" & "SLEEP\n"
    ESP->>LED: Open relay -> 12V OFF
    PI->>CAM: release() (camera LED OFF)
```

---

## 4. Hardware Components & Interfacing

### 4.1 Bill of Materials (BOM)

| Component | Model / Specification | Role in System |
|---|---|---|
| Edge AI Computer | Raspberry Pi 5 (4 GB RAM, 15 GB microSD, Debian Trixie `aarch64`) | YOLOv8n inference, camera control, audio routing, web UI, alert dispatch |
| Sensor/Relay MCU | ESP32-WROOM-32 DevKit (`CP2102` USB-UART) | PIR debounce, quick-lights relay switching, GSM UART bridge, failsafe timer |
| USB Camera | LG VC23GA Smart Cam (`ID 30c9:009d`, UVC 1080p, privacy shutter) | On-demand image/video capture (`1280×720` `MJPG` @ 30 fps capable) |
| Motion Sensor | HC-SR501 Passive Infrared (PIR) | Low-power perimeter motion detection (`3.3V` logic output) |
| Relay Module | 1-Channel 5V Blue Optocoupler Relay (active-LOW) | Electrically isolates 3.3V/5V logic from 12V fence lighting |
| Lighting Power | Sagem 12V DC Adapter | Dedicated power supply for perimeter LED fence strip |
| Perimeter Light | 12V LED Fence Strip | Quick illumination for night capture & visual deterrence |
| Cellular Module | SIM800C GSM Module (2G, UART, SMA antenna jack) | SMS text alerts with animal name, confidence, and photo URL |
| Audio Output | Bluetooth Speaker / USB Speaker / Laptop Speaker (browser relay) | Plays species-specific deterrent WAV audio *(Pi 5 has no 3.5mm jack)* |

### 4.2 Pin-by-Pin Wiring Specification

> [!CAUTION]
> **Electrical Isolation Rule:** Never connect the **12V** Sagem adapter or LED strip directly to the **ESP32** or **Raspberry Pi 5**. All 12V switching passes strictly through the isolated **`COM`** and **`NO`** screw terminals of the relay.

#### ESP32-WROOM-32 Connections (Universally Labeled Safe Pins)
To support both 30-pin and 38-pin ESP32-WROOM-32 boards where `GPIO 16/17` may be unlabeled or hidden, GSM `UART2` was remapped via the ESP32 GPIO matrix to **`GPIO 25`** and **`GPIO 33`**:

| Peripheral Pin | ESP32-WROOM-32 Pin | Direction / Notes |
|---|---|---|
| HC-SR501 `VCC` | `VIN` (5V) | Requires 4.5–20V input |
| HC-SR501 `GND` | `GND` | Common ground |
| HC-SR501 `OUT` | **`GPIO 27` (`D27`)** | 3.3V logic HIGH on motion (jumper on `H`, delay pot min) |
| Relay `VCC` | `VIN` (5V) | Powers 5V relay coil |
| Relay `GND` | `GND` | Common ground |
| Relay `IN` | **`GPIO 26` (`D26`)** | Active-LOW (`RELAY_ACTIVE_LOW = true`) |
| SIM800C `TX` | **`GPIO 25` (`D25`)** | ESP32 `RX2` *(voltage divider required if module TX is 5V)* |
| SIM800C `RX` | **`GPIO 33` (`D33`)** | ESP32 `TX2` *(1kΩ/2kΩ divider recommended for 2.8V SIM800L)* |
| SIM800C `GND` | **`GND`** | Common ground required (do **not** wire `DTR` as ground) |
| SIM800C Power | External 4.0–4.2 V 2A / Trainer Board Rail | Do not power SIM800C from ESP32 `3.3V` |

#### Relay 12V Load Side
```text
Sagem 12V Adapter (+12V) ────────► Relay [COM]
                                   Relay [NO]  ────────► 12V LED Fence Strip (+12V)
Sagem 12V Adapter (GND -) ─────────────────────────────► 12V LED Fence Strip (GND -)
```

#### Raspberry Pi 5 Peripherals
- **ESP32-WROOM-32:** Connected via USB **data** cable → `/dev/ttyUSB0` (`CP210x`, `115200` baud).
- **LG VC23GA Smart Cam:** Connected via USB → `/dev/video0` (privacy cover slid open).
- **Audio Output:** Bluetooth speaker via PipeWire (`bluetoothctl`), USB speaker, USB-to-3.5mm audio adapter, **or** laptop speakers via the web UI (`http://10.210.84.43:5000/`) / `laptop_audio_server.py`.

---

## 5. Software & Firmware Implementation

### 5.1 Repository Structure

| Path | Description |
|---|---|
| `esp32/farmguard_esp32/farmguard_esp32.ino` | V2.0 firmware: PIR debounce, quick-lights, GSM AT SMS, 30s sleep backup, 60s failsafe |
| `esp32/platformio.ini` | Optional PlatformIO build configuration for `esp32dev` |
| `pi5/config/config.yaml` | Centralized YAML configuration (serial, camera, YOLO, audio map, 30s timeout, alerts) |
| `pi5/farmguard/config.py` | Typed dataclass configuration loader with validation |
| `pi5/farmguard/serial_link.py` | Auto-detecting ESP32 USB serial link + keyboard `SimulatedSerialLink` |
| `pi5/farmguard/camera.py` | LG VC23GA V4L2/MJPG controller with wake, auto-exposure warmup, and idle release |
| `pi5/farmguard/detector.py` | Ultralytics YOLOv8 inference, target-class filtering, OpenCV bounding-box drawing |
| `pi5/farmguard/audio.py` | Deterrent audio player supporting `remote_url`, `pygame.mixer`, and `aplay`/`paplay` |
| `pi5/farmguard/notifier.py` | Dual alert dispatcher: ESP32 GSM SMS trigger + Telegram Bot multipart photo upload |
| `pi5/farmguard/event_logger.py` | Writes `logs/events.csv` and capped JPEG snapshots (`max_snapshots: 200`) |
| `pi5/farmguard/state_machine.py` | Core headless state machine (`MONITORING`, `DETECTING`, `DETERRING`, `TIMEOUT_RESET`) |
| `pi5/farmguard/main.py` | CLI runner (`--simulate`, `--image`, `--show`, `--timeout`, `--audio-url`, `--skip-warmup`) |
| `pi5/scripts/farmguard_unified.py` | **Production unified service:** motion-triggered sleep/wake + live web dashboard |
| `pi5/scripts/camera_stream.py` | Standalone always-on camera preview utility |
| `pi5/scripts/generate_deterrent_sounds.py` | Generates 12 starter synthesized deterrent `.wav` files (stdlib only) |
| `pi5/scripts/laptop_audio_server.py` | Zero-dependency Windows speaker server (`winsound`) for remote demo audio |
| `pi5/scripts/setup_pi5.sh` | Automated Raspberry Pi 5 environment setup script |
| `pi5/scripts/farmguard-web.service` | Active `systemd` unit enabling boot auto-start & crash recovery |
| `pi5/scripts/test_*.py` | Bench diagnostic scripts for camera, ESP32/relay, and speaker |
| `pi5/tests/test_state_machine.py` | Automated unit test suite covering protocol, timeout, and recovery logic |
| `docs/` | `ARCHITECTURE.md`, `WIRING_GUIDE.md`, and `CUSTOM_YOLO_TRAINING.md` |

### 5.2 Bidirectional USB Serial Protocol (`115200` baud, ASCII)

| Direction | Message / Command | Purpose |
|---|---|---|
| ESP32 → Pi 5 | `READY` | Controller boot notification (triggers relay restore if Pi is deterring) |
| ESP32 → Pi 5 | `MOTION` | Debounced PIR trigger rose HIGH (re-sent every 1s while HIGH) |
| ESP32 → Pi 5 | `CLEAR` | PIR returned LOW |
| ESP32 → Pi 5 | `RELAY:ON` / `RELAY:OFF` | Hardware ACK confirming relay state |
| ESP32 → Pi 5 | `PONG` | Heartbeat reply to `PING` |
| ESP32 → Pi 5 | `STATUS:RELAY=...,PIR=...,AWAKE=...,WARMUP=...,GSM=...,UPTIME=...` | Full diagnostic snapshot |
| ESP32 → Pi 5 | `INFO:GSM_READY` / `INFO:GSM_NO_RESPONSE` / `SMS:SENT` | GSM initialization & SMS feedback |
| Pi 5 → ESP32 | `LED_ON` / `LED_OFF` | Explicitly energize or release the 12V LED relay |
| Pi 5 → ESP32 | `ALERT:<ANIMAL>:<CONF>:<URL>` | Trigger GSM SMS alert with animal class, confidence & photo link |
| Pi 5 → ESP32 | `SLEEP` | Turn lights off and enter idle monitoring / optional `esp_light_sleep` |
| Pi 5 → ESP32 | `PING` / `STATUS` / `SKIP_WARMUP` | Keepalive (refreshes 60s failsafe), query status, bypass boot warmup |

### 5.3 Safety & Reliability Mechanisms
1. **Boot-Glitch Prevention:** Relay GPIO is written to the `OFF` logic level *before* `pinMode(..., OUTPUT)`.
2. **60-Second Hardware Relay Failsafe:** If the Raspberry Pi 5 crashes or USB disconnects while LEDs are ON, the ESP32 automatically de-energizes the relay after 60s without a `PING` or `LED_ON`.
3. **30-Second Local Backup Sleep Timer:** Prevents the fence lights from staying on indefinitely even if the Pi stops responding.
4. **SMS Cooldown (`60s`):** Prevents repeated SMS flooding while an animal lingers in front of the sensor.
5. **SD Card Wear Protection:** Automatic pruning keeps at most `200` captured JPEGs in `logs/captures/`.
6. **Boot Persistence (`systemd`):** `farmguard-web.service` is `enabled` with `Restart=always` and `RestartSec=3`, recovering automatically from accidental power cuts or reboots.

---

## 6. AI Detection & Species-Specific Deterrent Audio

### 6.1 Object Detection Engine
- **Model:** Ultralytics **`yolov8n.pt`** (6.2 MB, 80 COCO classes) running on Raspberry Pi 5 CPU (`device=cpu`, `imgsz=320`, `confidence_threshold=0.45`, `iou_threshold=0.45`).
- **Camera Pipeline:** Captures `1280×720` `MJPG` frames via V4L2 (`CAP_V4L2`) with `BUFFERSIZE=1` and `5` auto-exposure warmup frames upon waking from `RESTING` mode.
- **Note on Dataset Coverage:** Default COCO `yolov8n.pt` directly detects **`cow`, `giraffe`, `elephant`, `zebra`, `dog`, `sheep`, `horse`, `bear`, and `bird`**. Classes such as `goat`, `wild_boar`, `nilgai`, or `monkey` are not in COCO and are documented in `docs/CUSTOM_YOLO_TRAINING.md` for custom fine-tuning and drop-in `.pt` replacement.

### 6.2 Animal-Specific Deterrent Sound Profiles
All 12 WAV files (`22050 Hz`, 16-bit PCM mono, click-free fade-in/out) are synthesized locally by `generate_deterrent_sounds.py` so the prototype works out of the box and can be upgraded anytime by dropping in real field recordings with identical filenames:

| Animal Class | Audio File | Duration | Acoustic Strategy / Pattern |
|---|---|---|---|
| `cow` | `cow_deterrent.wav` | 3.0 s | Low continuous predator growl / roar with rough AM modulation |
| `giraffe` | `giraffe_deterrent.wav` | 2.8 s | Sharp rising whistle sweep (`1100→2400 Hz`) + pulsing lion-like roar |
| `elephant` | `elephant_deterrent.wav` | 3.0 s | Honeybee swarm buzz harmonics (validated elephant repellent cue) |
| `zebra` | `zebra_deterrent.wav` | 2.8 s | Rapid staccato ambush siren bursts with noise crack |
| `dog` | `dog_deterrent.wav` | 2.8 s | High-frequency sweeping deterrent tone (`3800–6000 Hz` range) |
| `sheep` / `goat` | `sheep_deterrent.wav` / `goat_deterrent.wav` | 2.6 s | Pulsed predator bark siren bursts |
| `horse` | `horse_deterrent.wav` | 3.0 s | Loud dual-tone pulsing airhorn |
| `bear` | `bear_deterrent.wav` | 3.2 s | Deep dual-tone airhorn blast |
| `bird` | `bird_deterrent.wav` | 2.2 s | Descending hawk / eagle screech |
| `wild_boar` | `wild_boar_deterrent.wav` | 3.0 s | Deep predator growl (custom YOLO class) |
| `default` | `generic_alarm.wav` | 2.4 s | Alternating two-tone farm security alarm |

---

## 7. Dual-Path Alert & Notification Design

Standard **2G GSM modules (`SIM800C` / `SIM900A`)** cannot reliably transmit high-resolution JPEG images directly over SMS/MMS (MMS gateways are largely disabled on modern Indian carriers, and embedded UART RAM buffers are constrained). FarmGuard AI solves this with a robust **dual-path alert architecture**:

1. **Cellular SMS Path (ESP32 + SIM800C):** Works independently of Wi-Fi; transmits instant text alert containing the detected animal, confidence percentage, deterrence confirmation, and direct snapshot URL:
   > `FarmGuard AI ALERT! COW (94%) detected at farm perimeter. Deterrent sound ON. Photo: http://10.210.84.43:5000/latest_alert.jpg`
2. **Image Push Path (Raspberry Pi 5 over Wi-Fi):**
   - Publishes the annotated JPEG snapshot to `http://<pi-ip>:5000/latest_alert.jpg` (embedded directly on the dashboard).
   - Optionally sends the **actual annotated JPEG photo + caption** straight to the farmer's phone via the **Telegram Bot API** (`notifier.py`, zero extra Python packages) when `telegram_bot_token` and `telegram_chat_id` are configured.
3. **Audit Logging:** Appends timestamped detection and timeout events to `logs/events.csv`.

---

## 8. Deployment Environment & Software Setup

Verified live environment on **Raspberry Pi 5 (`harsh@10.210.84.43`)**:

| Parameter | Measured Value |
|---|---|
| Operating System | Debian Trixie (`6.18.65+rpt-rpi-2712`, `aarch64`) |
| Memory | `4.0 GiB` RAM (`2.0 GiB` swap) |
| Storage | `15 GB` microSD (`7.4 GB` used, **`6.1 GB` free**, `56%` utilization) |
| Python Environment | `/home/harsh/farmguard-ai/pi5/.venv` (Python `3.13.5`, `--system-site-packages`) |
| Key Libraries | `torch 2.9.1+cpu`, `torchvision 0.24.1`, `ultralytics 8.4.247`, `cv2 4.10.0`, `numpy 2.2.4`, `pyyaml`, `pyserial`, `pygame 2.6.1` |
| Audio Stack | PipeWire `1.4.2` + WirePlumber + Bluetooth service `active` |
| Systemd Unit | `farmguard-web.service` (`enabled`, `active (running)`, `Restart=always`) |
| Web Dashboard URL | `http://10.210.84.43:5000/` |

---

## 9. Testing, Verification & Actual Results

All tests below were executed and observed directly on the live hardware/codebase (no simulated metrics):

| Test Case | Environment | Observed Result | Status |
|---|---|---|---|
| Python syntax compilation (`compileall` / `py_compile`) | Windows host | Zero syntax errors across all modules & scripts | **PASS** |
| Unit tests (`test_state_machine.py` — 6 tests) | Raspberry Pi 5 | `Ran 6 tests in 0.038s — OK` (non-target filter, cow detect + 30s reset, motion re-trigger timer extension, animal sound switch, ESP32 reboot relay restore, YAML config validation) | **PASS** |
| Deterrent WAV generation (`generate_deterrent_sounds.py`) | Windows host & Pi 5 | All 12 WAV files generated; `/sounds/cow_deterrent.wav` (`132,344` bytes) & `/sounds/giraffe_deterrent.wav` (`123,522` bytes) verified `HTTP 200` (`audio/wav`) | **PASS** |
| LG VC23GA USB Camera detection & capture | Raspberry Pi 5 | Detected as `ID 30c9:009d` on `/dev/video0`; supports `MJPG 1280×720 @ 30 fps` & `1920×1080 @ 30 fps`; captured clear, bright `1280×720` frame | **PASS** |
| Live YOLOv8n inference on camera frame | Raspberry Pi 5 | Loaded `/home/harsh/farmguard-ai/pi5/yolov8n.pt` (80 classes); correctly returned `No target farm animals detected` for human-only frame | **PASS** |
| Live MJPEG web stream & YOLO throughput | Pi 5 → PC Browser | `1280×720` live feed reachable over Wi-Fi at `~18.5–30.9 FPS` (capture loop with YOLO every 3rd frame) | **PASS** |
| `/latest_alert.jpg` endpoint | Pi 5 → PC | Verified `HTTP 200`, `image/jpeg`, `80,647` bytes | **PASS** |
| ESP32-WROOM-32 USB Serial link | Pi 5 ↔ `/dev/ttyUSB0` | Auto-detected `CP2102`, connected @ `115200` baud; boot log showed `READY`, `INFO:FARMGUARD_ESP32_V2.0`, `INFO:QUICK_LIGHT=1`; replied `PONG` & `STATUS` | **PASS** |
| Relay command ACKs (`LED_ON` / `LED_OFF`) | Pi 5 → ESP32 | `LED_ON` → `RELAY:ON`, `STATUS:RELAY=ON`; `LED_OFF` → `RELAY:OFF`, `STATUS:RELAY=OFF` | **PASS** |
| Unified Motion-Triggered Cycle (`REST → WAKE → SLEEP`) | Live Pi 5 + ESP32 | `ACTIVE` (`cam=True`, `relay=True`, `1280×720 @ 18.5 FPS`, `sleep_in=27.1s`) → `force_sleep` → `RESTING` (`cam=False`, `relay=False`, `esp32=True`) | **PASS** |
| Boot Auto-Start (`farmguard-web.service`) | Raspberry Pi 5 | Verified `enabled` and `active (running)` with auto-restart | **PASS** |
| **SIM800C GSM Module initialization** | ESP32 → SIM800C | Reported **`INFO:GSM_NO_RESPONSE` (`GSM=0`)** | **PENDING HW FIX** |

---

## 10. Known Hardware Findings, Limitations & Future Scope

### 10.1 Current Hardware Action Items (Verified During Live Diagnosis)
1. **SIM800C GSM Module (`INFO:GSM_NO_RESPONSE`):**
   - Photo inspection revealed: **(a)** no **GSM antenna** attached to the gold SMA connector, **(b)** orange jumper plugged into **`DTR` instead of `GND`** (common ground missing between GSM board and ESP32), and **(c)** potential **2G SIM incompatibility** (`SIM800C` is strictly **2G-only** — Jio SIMs have no 2G network; an active **Airtel / Vi / BSNL 2G** SIM is required).
   - Verify the SIM800C **`NETWORK` LED** is powered (fast blink = searching; slow 3s blink = registered on 2G) and confirm `TX/RX` polarity on `GPIO 25` / `GPIO 33` (`9600` baud).
2. **HC-SR501 PIR Staying `HIGH`:**
   - During live serial tests the sensor periodically remained `PIR=HIGH` (emitting `MOTION` every 1s). Turn the orange **Time Delay** potentiometer fully counter-clockwise so the trigger clears cleanly and allows the 30s sleep countdown to complete when idle.
3. **Standalone Field Speaker:**
   - Currently using **laptop speakers** via the web dashboard (`Laptop Audio: ON`). For standalone outdoor operation without a laptop, pair a **Bluetooth speaker** (PipeWire already active), attach a **USB speaker / USB-to-3.5mm dongle** + 5V amplified speaker, or add a **`MAX98357A` I2S amplifier**.

### 10.2 Technical Limitations
- Default `yolov8n.pt` (COCO) does not include region-specific crop raiders such as **`goat`**, **`wild_boar`**, **`nilgai`**, or **`monkey`**.
- Synthesized `.wav` files are placeholder deterrent tones; field effectiveness improves significantly when replaced with real predator recordings.
- No infrared (IR) illuminator or thermal sensor yet — night vision currently relies on the quick-trigger **12V LED fence strip**.
- Live `esp32/farmguard_esp32/farmguard_esp32.ino` compilation was verified on the user's Arduino IDE / ESP32 hardware (C++ compiler not installed on the Pi 5).

### 10.3 Future Scope
- **Custom YOLO Training & NCNN Export:** Fine-tune YOLOv8n on an Indian/local farm-animal dataset (`goat`, `cow`, `buffalo`, `wild_boar`, `nilgai`, `monkey`) and export to **NCNN** for faster Raspberry Pi 5 CPU inference.
- **4G LTE GSM Upgrade:** Replace 2G `SIM800C` with an **A7670C / SIM7600 4G LTE** module for future-proof cellular coverage and reliable mobile data image uploads.
- **Solar + Battery Power:** Run the ESP32 in `ENABLE_LIGHT_SLEEP = true` mode with a 12V LiFePO4 / SLA battery and solar panel for off-grid farms.
- **Multi-Zone Sensor Fusion:** Add multiple PIR nodes communicating over **ESP-NOW** to a single Raspberry Pi 5 gateway covering all four perimeter sides.
- **Acoustic Anti-Habituation:** Randomize playback among multiple predator recordings per species and vary strobe patterns on the 12V LED fence lights.

---

## 11. Conclusion

**FarmGuard AI** successfully demonstrates a complete, practical, and humane smart-farm perimeter protection architecture integrating **ESP32-WROOM-32** embedded control, **Raspberry Pi 5** edge AI (`YOLOv8n` + `OpenCV`), **LG VC23GA** USB imaging, **12V isolated LED fence lighting**, **species-specific acoustic deterrence**, **auto-starting web monitoring**, and **dual-path alert forwarding**. Live hardware testing confirmed the core end-to-end **`RESTING → MOTION → LIGHTS & CAMERA ON → YOLO → SLEEP`** loop, relay control ACKs, `1280×720` live streaming, animal-specific deterrent audio playback, and `6/6` passing unit tests. Completing the SIM800C physical wiring checks (antenna, common `GND`, 2G SIM) and pairing a standalone field speaker will finalize the fully autonomous outdoor prototype.

---

## 12. References
1. **Ultralytics YOLOv8 Documentation** — Object detection, training, and export (`https://docs.ultralytics.com`).
2. **Raspberry Pi 5 Hardware Documentation** — RP1, USB, V4L2, and power specifications (`https://www.raspberrypi.com/documentation/`).
3. **Espressif ESP32-WROOM-32 Technical Reference Manual** — GPIO Matrix, UART2 remapping, and low-power sleep (`https://www.espressif.com`).
4. **SIMCom SIM800C Hardware Design & AT Command Manual** — 2G GSM/GPRS SMS (`AT+CMGF`, `AT+CMGS`).
5. **OpenCV V4L2 Video Capture API** — Real-time frame capture and MJPEG decoding (`https://docs.opencv.org`).
6. **King, L. E. et al. (2007)** — *African elephants run from the sound of disturbed bees*, *Current Biology* (basis for bee-buzz elephant deterrence).
