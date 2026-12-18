# FarmGuard AI — System Architecture & Operation Flow

This document translates the **FarmGuard AI** reference architecture into software modules, state transitions, and the exact USB Serial communication protocol between the **ESP32** and **Raspberry Pi 5**.

---

## 1. End-to-End Hardware & Software Flowchart (Steps 01–09)

```mermaid
flowchart TD
    S1["01. Animal Intrusion (enters farm perimeter)"] --> S2["02. HC-SR501 PIR Motion Sensor (HIGH logic signal)"]
    S2 --> S3["03. ESP32 DevKit (debounce + 30s warmup + packet prep)"]
    S3 -->|"USB Serial 115200 baud: MOTION"| S4["04. Raspberry Pi 5 Serial Listener"]
    S4 --> S5["05. Wake LG VC23GA USB Camera (OpenCV V4L2 + warmup frames)"]
    S5 --> S6["06. YOLO AI Object Detection (filter target animals)"]
    S6 -->|"No target animal"| MON["Release Camera & Return to MONITORING"]
    S6 -->|"Target animal detected"| S7["07. Animal-Specific Deterrent Audio (5V USB / Amplified Speaker)"]
    S6 -->|"Target animal detected"| S8["08. Signal ESP32: LED_ON -> Relay Closes -> 12V LED Fence Strip ON"]
    S7 --> S9["09. Timeout & System Reset (No motion / target for 30s)"]
    S8 --> S9
    S9 -->|"Stop audio + LED_OFF + release camera"| MON
    MON --> S1
```

---

## 2. Software State Machine (`pi5/farmguard/state_machine.py`)

```mermaid
stateDiagram-v2
    [*] --> MONITORING
    MONITORING --> DETECTING : ESP32 sends "MOTION"
    DETECTING --> MONITORING : Burst finishes with no target animal
    DETECTING --> DETERRING : Target animal detected (conf >= threshold)
    DETERRING --> DETERRING : "MOTION" or re-check refreshes 30s timer (switches audio if animal changes)
    DETERRING --> TIMEOUT_RESET : Elapsed >= timeout_seconds (default 30s)
    TIMEOUT_RESET --> MONITORING : Stop audio, send LED_OFF, release camera, log event
```

---

## 3. Sequence Diagram (Detection, Deterrence & Safety Failsafe)

```mermaid
sequenceDiagram
    participant PIR as HC-SR501 PIR
    participant ESP as ESP32 Firmware
    participant PI as Raspberry Pi 5
    participant CAM as LG VC23GA
    participant YOLO as YOLOv8 Model
    participant SPK as 5V Speaker
    participant LED as Relay + 12V LED Strip

    PIR->>ESP: OUT = HIGH (debounced 150ms)
    ESP->>PI: "MOTION\n"
    PI->>CAM: Open V4L2 stream & discard warmup frames
    CAM-->>PI: Fresh BGR frame (1280x720)
    PI->>YOLO: predict(frame, imgsz=320)
    YOLO-->>PI: [cow: 0.94]
    par Deterrent Action
        PI->>SPK: Play cow_deterrent.wav (loop)
    and Fence Lighting
        PI->>ESP: "LED_ON\n"
        ESP->>LED: Close relay (COM-NO) -> 12V ON
        ESP-->>PI: "RELAY:ON\n"
    end
    loop Every 15s while DETERRING
        PI->>ESP: "PING\n"
        ESP-->>PI: "PONG\n" (resets 60s failsafe timer)
    end
    Note over PI: 30s with no MOTION and no target animal
    PI->>SPK: stop()
    PI->>ESP: "LED_OFF\n"
    ESP->>LED: Open relay -> 12V OFF
    ESP-->>PI: "RELAY:OFF\n"
    PI->>CAM: release()
```

---

## 4. USB Serial Protocol (`115200` baud, newline-terminated ASCII)

### ESP32 → Raspberry Pi 5
| Message | Meaning |
|---|---|
| `READY` | ESP32 booted and serial initialized |
| `MOTION` | Debounced PIR trigger rose HIGH (or periodic 1s heartbeat while PIR stays HIGH) |
| `CLEAR` | PIR signal returned LOW |
| `RELAY:ON` | Confirmation ACK that relay is closed (12V LEDs ON) |
| `RELAY:OFF` | Confirmation ACK that relay is open (12V LEDs OFF) |
| `PONG` | Response to `PING` |
| `STATUS:RELAY=...,PIR=...,WARMUP=...,UPTIME=...` | Response to `STATUS` |
| `INFO:<msg>` | Diagnostic status (e.g. `PIR_WARMUP_COMPLETE`, `RELAY_FAILSAFE_TRIGGERED`) |
| `ERR:<reason>` | Invalid/oversized command |

### Raspberry Pi 5 → ESP32
| Command | Action |
|---|---|
| `LED_ON` | Close relay → turn 12V LED fence strip ON |
| `LED_OFF` | Open relay → turn 12V LED fence strip OFF |
| `PING` | Keepalive check (refreshes ESP32 60s safety failsafe timer when relay is ON) |
| `STATUS` | Query relay, PIR, warmup state, and uptime |
| `SKIP_WARMUP` | End HC-SR501 30s boot warmup immediately (bench demo only) |

---

## 5. Module Responsibilities

| File | Responsibility |
|---|---|
| `esp32/farmguard_esp32/farmguard_esp32.ino` | PIR debounce, 30s warmup guard, motion re-trigger, relay switching, 60s safety failsafe |
| `pi5/farmguard/config.py` | Loads & validates `pi5/config/config.yaml` into typed dataclasses |
| `pi5/farmguard/serial_link.py` | Auto-detecting thread-safe ESP32 USB serial link + keyboard `SimulatedSerialLink` |
| `pi5/farmguard/camera.py` | LG VC23GA wake/open (V4L2 + MJPEG), warmup frames, capture & idle release |
| `pi5/farmguard/detector.py` | Ultralytics YOLO inference, target-class filtering, OpenCV bounding-box annotation |
| `pi5/farmguard/audio.py` | Animal-specific WAV playback via `pygame.mixer` with `aplay`/`paplay` fallback |
| `pi5/farmguard/event_logger.py` | Appends intrusion & timeout events to `logs/events.csv`, saves capped snapshots |
| `pi5/farmguard/state_machine.py` | Orchestrates states `MONITORING`, `DETECTING`, `DETERRING`, `TIMEOUT_RESET` |
| `pi5/farmguard/main.py` | CLI entry point with `--simulate`, `--image`, `--show`, `--timeout`, `--skip-warmup` |

---

## 6. Reliability & Safety Features
- **Hardware Relay Failsafe (60s):** If the Raspberry Pi 5 loses power, crashes, or the USB cable unplugs while LEDs are ON, the ESP32 automatically opens the relay after 60 seconds without a `PING`/`LED_ON`.
- **ESP32 Reboot Recovery:** If the ESP32 resets during active deterrence and sends `READY`, the Pi 5 immediately re-sends `LED_ON` to restore lighting.
- **Boot-Glitch Protection:** ESP32 sets the relay pin to the OFF level *before* calling `pinMode(..., OUTPUT)` so the 12V LEDs never flash on startup.
- **SD Card Protection:** `max_snapshots: 200` automatically prunes oldest JPEGs in `logs/captures/`.
