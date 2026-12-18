# FarmGuard AI — Hardware Wiring & Setup Guide

> **SAFETY WARNING:** Never connect the **12V** side of the Sagem adapter or LED strip to the **ESP32** or **Raspberry Pi 5** GPIO pins. The blue relay module completely isolates the 12V lighting circuit from the 3.3V/5V logic circuit.

---

## 1. Component Checklist
- Raspberry Pi 5 (with official 27W USB-C power supply recommended)
- SSG-ESP32 / ESP32 DevKit V1
- USB data cable (Micro-USB or USB-C depending on your ESP32 board) — **must support data, not charge-only**
- HC-SR501 PIR Motion Sensor
- LG VC23GA Full HD 1080p USB Smart Cam
- 1-Channel 5V Blue Relay Module (optocoupler type)
- Sagem 12V DC Power Adapter (check current rating >= LED strip draw, typically 1A–2A)
- 12V LED Fence Strip
- 5V Amplified Speaker / USB Speaker
- Jumper wires (Female-to-Female & Male-to-Female)

---

## 2. Pin-by-Pin Wiring Table

### A. HC-SR501 PIR Sensor → ESP32
| HC-SR501 Pin | ESP32 Pin | Notes |
|---|---|---|
| `VCC` | `VIN` (5V) | HC-SR501 requires 4.5V–20V (do NOT use 3.3V unless bypassing its regulator) |
| `GND` | `GND` | Common ground |
| `OUT` | `GPIO 27` | Outputs **3.3V** logic HIGH on motion — safe directly for ESP32 |

**HC-SR501 Onboard Settings:**
- **Trigger Jumper:** Set to **`H`** (Repeatable Trigger) for reliable continuous presence tracking.
- **Time Delay Potentiometer (orange dial):** Turn fully **counter-clockwise** (minimum ~3–5 seconds). The ESP32 + Pi 5 software controls the exact **30-second** reset timeout cleanly.
- **Sensitivity Potentiometer:** Start near the middle (~4–5 m), then tune for your farm perimeter / demo bench.

---

### B. Blue 1-Channel Relay Module (Control Side) → ESP32
| Relay Control Pin | ESP32 Pin | Notes |
|---|---|---|
| `VCC` | `VIN` (5V) | Powers the 5V relay coil |
| `GND` | `GND` | Common ground |
| `IN` | `GPIO 26` | Most blue modules are **ACTIVE-LOW** (`LOW` = relay ON) |

> **Troubleshooting Note (3.3V vs 5V Relay Trigger):**  
> Most blue optocoupler relays trigger fine from ESP32's 3.3V GPIO when `VCC` is 5V. If the relay LED lights faintly and the relay does *not* click, either use a simple NPN transistor driver (`2N2222`/`BC547` + `1kΩ` base resistor) or a 3.3V↔5V logic level shifter on `IN`. If your relay clicks ON when GPIO is `HIGH` (active-HIGH board), change `RELAY_ACTIVE_LOW` to `false` in `esp32/farmguard_esp32/farmguard_esp32.ino`.

---

### C. Relay Load Side → Sagem 12V Adapter & 12V LED Fence Strip
Use the **COM** and **NO** (Normally Open) screw terminals on the blue relay so the LEDs stay **OFF** when idle or powered down:

```text
Sagem 12V Adapter (+12V) ────────► Relay [COM]
                                   Relay [NO]  ────────► 12V LED Fence Strip (+12V)
Sagem 12V Adapter (GND -) ─────────────────────────────► 12V LED Fence Strip (GND -)
```

- Leave **`NC`** (Normally Closed) empty.
- Double-check polarity (`+12V` vs `GND`) on both the Sagem adapter barrel jack/wires and the LED strip before powering on.

---

### D. Peripherals → Raspberry Pi 5
| Peripheral | Pi 5 Port | Notes |
|---|---|---|
| ESP32 DevKit | Any USB-A port | Appears as `/dev/ttyUSB0` or `/dev/ttyACM0` |
| **LG VC23GA** USB Camera | USB 3.0 (blue) or USB 2.0 port | **Slide open the physical privacy shutter!** Appears as `/dev/video0` |
| 5V Amplified / USB Speaker | USB port (for USB speaker) + Pi audio / USB audio adapter | Remember Pi 5 has **no 3.5mm audio jack**! Use a USB speaker or USB-to-3.5mm audio dongle for an AUX amplified speaker |

> **Important Pi 5 Detail:** The Raspberry Pi 5 removed the onboard 3.5mm headphone jack found on Pi 4. If your 5V amplified speaker uses a 3.5mm AUX plug, connect it via an inexpensive **USB sound card / USB-to-3.5mm adapter** (or use a native USB speaker).
