/*
 * FarmGuard AI — ESP32 Controller Firmware (V2.0)
 * =========================================================
 * Complete Motion -> Quick Lights -> Pi Camera/YOLO -> GSM SMS Alert -> 30s Sleep Cycle
 *
 * Hardware Connections:
 *   1. HC-SR501 PIR Sensor:
 *        VCC -> ESP32 VIN (5V)
 *        GND -> ESP32 GND
 *        OUT -> GPIO 27  (3.3V logic safe)
 *   2. Blue 1-Channel 5V Relay Module (controls Sagem 12V adapter + 12V LED Fence Strip):
 *        VCC -> ESP32 VIN (5V)
 *        GND -> ESP32 GND
 *        IN  -> GPIO 26  (RELAY_ACTIVE_LOW = true for standard blue optocoupler relays)
 *        Load side: 12V (+) -> COM, NO -> LED Strip (+), 12V GND -> LED Strip (GND)
 *   3. GSM Module (SIM800L / SIM900A / A7670 / SIM7600) — Optional, for SMS Alerts:
 *        (Remapped via ESP32 GPIO matrix so it works on 30-pin & 38-pin ESP32-WROOM-32
 *         even if GPIO 16 / 17 aren't labeled on the board!)
 *        TX  -> ESP32 GPIO 25 (D25)  [ESP32 RX2 — use voltage divider if GSM TX is 5V logic!]
 *        RX  -> ESP32 GPIO 33 (D33)  [ESP32 TX2 — SIM800L uses 2.8V logic; 1k/2k divider recommended]
 *        GND -> Common GND with ESP32
 *        VCC -> Dedicated 4.0V-4.2V 2A supply (for SIM800L — do NOT power from ESP32 3.3V!)
 *   4. USB Data Cable -> Raspberry Pi 5 (115200 baud)
 *
 * Sequence of Operation:
 *   1. PIR detects motion -> ESP32 IMMEDIATELY turns 12V LED fence lights ON ("quick lights")
 *      so the LG VC23GA camera captures a bright, clear frame even at night.
 *   2. ESP32 sends "MOTION" over USB Serial to Raspberry Pi 5.
 *   3. Pi 5 wakes LG VC23GA camera, clicks image, runs YOLO to verify target animal
 *      (cow, giraffe, elephant, zebra, dog, sheep, horse, bear, bird, etc.).
 *   4. Pi 5 plays the animal-specific fear deterrent sound (cow != giraffe != elephant...)
 *      and forwards the annotated IMAGE alert over Wi-Fi (Telegram Bot API / web URL).
 *   5. Pi 5 sends "ALERT:<ANIMAL>:<CONF>[:<IMAGE_URL>]" to ESP32 -> GSM module sends SMS alert
 *      to the farmer's phone with the animal name, confidence, and photo link.
 *   6. If Pi 5 sees NO target animal (false alarm), it sends "LED_OFF" to turn lights off.
 *   7. If NO motion for 30 seconds -> Pi 5 stops sound, sends "LED_OFF" + "SLEEP", releases
 *      camera -> ESP32 turns lights OFF and enters low-power monitoring / optional light sleep.
 *
 * Note on SMS vs Image:
 *   Standard GSM SMS (SIM800L/SIM900A) cannot embed high-resolution JPEG images directly
 *   (MMS is largely disabled on modern carriers). So FarmGuard AI uses the best dual path:
 *     - GSM Module (ESP32): Instant SMS text alert + direct photo link (works even without Wi-Fi)
 *     - Pi 5 / Wi-Fi (Telegram Bot API): Sends the actual annotated JPEG image to your phone!
 */

#include <Arduino.h>
#include "esp_sleep.h"

// =======================
// PIN & HARDWARE CONFIG
// =======================
constexpr uint8_t PIR_PIN            = 27;     // HC-SR501 OUT (3.3V logic)
constexpr uint8_t RELAY_PIN          = 26;     // Blue 1-ch relay IN
constexpr uint8_t STATUS_LED_PIN     = 2;      // Onboard ESP32 blue status LED
constexpr bool    RELAY_ACTIVE_LOW   = true;   // true = LOW closes relay

// Turn 12V LED fence lights ON immediately on PIR motion for clear camera capture
constexpr bool    QUICK_LIGHT_ON_MOTION = true;

// =======================
// GSM MODULE CONFIG (SIM800L / SIM900A / A7670)
// =======================
constexpr bool          GSM_ENABLED        = false;            // Set true once GSM module is wired
// Remapped to universally labeled pins on 30-pin & 38-pin ESP32-WROOM-32 boards:
// (Avoid 6-11, and never use input-only pins 34/35/36/39 as TX!)
constexpr uint8_t       GSM_RX_PIN         = 25;               // Connect to GSM TX  (label: D25 / 25)
constexpr uint8_t       GSM_TX_PIN         = 33;               // Connect to GSM RX  (label: D33 / 33)
constexpr unsigned long GSM_BAUD           = 9600;             // 9600 for SIM800L/SIM900A, 115200 for some 4G modules
const char*             ALERT_PHONE_NUMBER = "+91XXXXXXXXXX";  // Farmer mobile number with country code
constexpr unsigned long SMS_COOLDOWN_MS    = 60000UL;          // Min 60s between SMS alerts (avoid spam)

// Optional ESP32 hardware light-sleep after 30s idle (battery mode ONLY).
// Keep false when powered over USB by Raspberry Pi 5 so USB Serial stays instantly connected.
constexpr bool          ENABLE_LIGHT_SLEEP = false;

// =======================
// TIMING CONFIG (ms)
// =======================
constexpr unsigned long SERIAL_BAUD          = 115200;
constexpr unsigned long PIR_WARMUP_MS        = 30000UL; // HC-SR501 boot stabilization (30s)
constexpr unsigned long DEBOUNCE_MS          = 150UL;   // Reject noise shorter than 150 ms
constexpr unsigned long MOTION_RETRIGGER_MS  = 1000UL;  // Re-send "MOTION" every 1s while PIR stays HIGH
constexpr unsigned long IDLE_SLEEP_MS        = 30000UL; // Local 30s no-motion lights-off / sleep backup
constexpr unsigned long RELAY_FAILSAFE_MS    = 60000UL; // Hard safety off if Pi stops communicating for 60s
constexpr unsigned long HEARTBEAT_BLINK_MS   = 1000UL;

// =======================
// RUNTIME STATE
// =======================
bool          relayIsOn          = false;
bool          systemAwake        = false;
bool          warmupActive       = true;
bool          gsmReady           = false;

unsigned long bootTimeMs         = 0;
unsigned long lastRelayCmdMs     = 0;
unsigned long lastMotionSeenMs   = 0;
unsigned long lastMotionSentMs   = 0;
unsigned long lastSmsSentMs      = 0;

// PIR debounce state
int           lastRawPirState    = LOW;
int           stablePirState     = LOW;
unsigned long lastPirChangeMs    = 0;

// Serial command buffer
constexpr size_t CMD_BUF_SIZE = 192;
char             cmdBuffer[CMD_BUF_SIZE];
size_t           cmdLen = 0;

// Status LED blink
unsigned long lastBlinkMs = 0;
bool          blinkState  = false;

HardwareSerial gsmSerial(2);

// =======================
// RELAY CONTROL
// =======================
void applyRelayOutput(bool turnOn) {
    uint8_t level = RELAY_ACTIVE_LOW ? (turnOn ? LOW : HIGH) : (turnOn ? HIGH : LOW);
    digitalWrite(RELAY_PIN, level);
    relayIsOn = turnOn;
    if (turnOn) {
        lastRelayCmdMs = millis();
        digitalWrite(STATUS_LED_PIN, HIGH);
    }
}

void setRelay(bool turnOn, bool notifyPi = true) {
    applyRelayOutput(turnOn);
    if (notifyPi) {
        Serial.println(turnOn ? "RELAY:ON" : "RELAY:OFF");
    }
}

// =======================
// GSM SMS HELPERS
// =======================
bool sendAtCommand(const char* cmd, const char* expect, unsigned long timeoutMs = 2000) {
    while (gsmSerial.available()) {
        gsmSerial.read();
    }
    gsmSerial.println(cmd);
    unsigned long start = millis();
    String resp;
    while (millis() - start < timeoutMs) {
        while (gsmSerial.available()) {
            char c = static_cast<char>(gsmSerial.read());
            resp += c;
        }
        if (resp.indexOf(expect) >= 0) {
            return true;
        }
        delay(10);
    }
    return false;
}

void initGsm() {
    if (!GSM_ENABLED) {
        Serial.println("INFO:GSM_DISABLED");
        return;
    }
    gsmSerial.begin(GSM_BAUD, SERIAL_8N1, GSM_RX_PIN, GSM_TX_PIN);
    delay(800);

    if (!sendAtCommand("AT", "OK", 2000)) {
        Serial.println("INFO:GSM_NO_RESPONSE");
        gsmReady = false;
        return;
    }
    sendAtCommand("ATE0", "OK", 1000);          // Echo off
    gsmReady = sendAtCommand("AT+CMGF=1", "OK", 1500); // Text mode SMS
    Serial.println(gsmReady ? "INFO:GSM_READY" : "INFO:GSM_INIT_FAILED");
}

void sendSmsAlert(const char* animal, const char* conf, const char* imageUrl) {
    unsigned long now = millis();
    if (lastSmsSentMs != 0 && (now - lastSmsSentMs < SMS_COOLDOWN_MS)) {
        Serial.println("INFO:SMS_COOLDOWN_SKIPPED");
        return;
    }

    char message[220];
    if (imageUrl && imageUrl[0] != '\0') {
        snprintf(
            message,
            sizeof(message),
            "FarmGuard AI ALERT! %s (%s%%) detected at farm perimeter. Deterrent sound ON. Photo: %s",
            animal,
            conf,
            imageUrl
        );
    } else {
        snprintf(
            message,
            sizeof(message),
            "FarmGuard AI ALERT! %s (%s%%) detected at farm perimeter. Deterrent sound & fence lights ON.",
            animal,
            conf
        );
    }

    Serial.print("INFO:ALERT_MSG=");
    Serial.println(message);

    if (!GSM_ENABLED) {
        Serial.println("SMS:SIMULATED");
        lastSmsSentMs = now;
        return;
    }

    if (!gsmReady) {
        initGsm();
        if (!gsmReady) {
            Serial.println("SMS:FAILED_GSM_NOT_READY");
            return;
        }
    }

    gsmSerial.print("AT+CMGS=\"");
    gsmSerial.print(ALERT_PHONE_NUMBER);
    gsmSerial.println("\"");

    unsigned long waitPrompt = millis();
    bool gotPrompt = false;
    while (millis() - waitPrompt < 3000) {
        if (gsmSerial.available() && gsmSerial.read() == '>') {
            gotPrompt = true;
            break;
        }
        delay(10);
    }
    if (!gotPrompt) {
        Serial.println("SMS:FAILED_NO_PROMPT");
        return;
    }

    gsmSerial.print(message);
    gsmSerial.write(26); // Ctrl+Z to send SMS

    unsigned long waitSend = millis();
    String resp;
    while (millis() - waitSend < 10000) {
        while (gsmSerial.available()) {
            resp += static_cast<char>(gsmSerial.read());
        }
        if (resp.indexOf("+CMGS:") >= 0 || resp.indexOf("OK") >= 0) {
            lastSmsSentMs = now;
            Serial.println("SMS:SENT");
            return;
        }
        if (resp.indexOf("ERROR") >= 0) {
            Serial.println("SMS:FAILED_ERROR");
            return;
        }
        delay(20);
    }
    Serial.println("SMS:FAILED_TIMEOUT");
}

// =======================
// SLEEP / WAKE MANAGEMENT
// =======================
void enterSleepMode(const char* reason) {
    systemAwake = false;
    if (relayIsOn) {
        setRelay(false, true);
    }
    Serial.print("SLEEP:ON:");
    Serial.println(reason);

    if (ENABLE_LIGHT_SLEEP) {
        // Wake immediately when HC-SR501 PIR drives GPIO 27 HIGH
        esp_sleep_enable_ext0_wakeup(GPIO_NUM_27, 1);
        Serial.flush();
        esp_light_sleep_start();
        // After waking from PIR:
        unsigned long now = millis();
        systemAwake = true;
        lastMotionSeenMs = now;
        lastMotionSentMs = now;
        if (QUICK_LIGHT_ON_MOTION) {
            setRelay(true, true);
        }
        Serial.println("MOTION");
    }
}

// =======================
// STATUS & SERIAL COMMANDS
// =======================
void sendStatus() {
    Serial.print("STATUS:RELAY=");
    Serial.print(relayIsOn ? "ON" : "OFF");
    Serial.print(",PIR=");
    Serial.print(stablePirState == HIGH ? "HIGH" : "LOW");
    Serial.print(",AWAKE=");
    Serial.print(systemAwake ? "1" : "0");
    Serial.print(",WARMUP=");
    Serial.print(warmupActive ? "1" : "0");
    Serial.print(",GSM=");
    Serial.print(gsmReady ? "1" : "0");
    Serial.print(",UPTIME=");
    Serial.println(millis());
}

void parseAlertCommand(char* args) {
    // Expected: <ANIMAL>:<CONF>[:<IMAGE_URL>]
    // Example:  COW:94:http://10.210.84.43:5000/latest_alert.jpg
    char* animal = strtok(args, ":");
    char* conf   = strtok(nullptr, ":");
    char* url    = strtok(nullptr, ""); // Rest of string preserves "http://..." colon!

    if (!animal) {
        animal = const_cast<char*>("UNKNOWN");
    }
    if (!conf) {
        conf = const_cast<char*>("0");
    }
    if (!url) {
        url = const_cast<char*>("");
    }
    sendSmsAlert(animal, conf, url);
}

void handleCommand(char* rawCmd) {
    // Trim leading/trailing spaces & CR/LF
    while (*rawCmd == ' ' || *rawCmd == '\t') {
        rawCmd++;
    }
    size_t len = strlen(rawCmd);
    while (len > 0 && (rawCmd[len - 1] == ' ' || rawCmd[len - 1] == '\t' || rawCmd[len - 1] == '\r' || rawCmd[len - 1] == '\n')) {
        rawCmd[--len] = '\0';
    }
    if (len == 0) {
        return;
    }

    // Preserve URL case for ALERT:<ANIMAL>:<CONF>:<URL>
    if (strncasecmp(rawCmd, "ALERT:", 6) == 0) {
        systemAwake = true;
        lastMotionSeenMs = millis();
        parseAlertCommand(rawCmd + 6);
        return;
    }

    // Uppercase simple commands
    for (size_t i = 0; i < len; i++) {
        if (rawCmd[i] >= 'a' && rawCmd[i] <= 'z') {
            rawCmd[i] = rawCmd[i] - 'a' + 'A';
        }
    }

    if (strcmp(rawCmd, "LED_ON") == 0) {
        systemAwake = true;
        lastMotionSeenMs = millis();
        setRelay(true, true);
    } else if (strcmp(rawCmd, "LED_OFF") == 0) {
        setRelay(false, true);
    } else if (strcmp(rawCmd, "SLEEP") == 0) {
        enterSleepMode("PI_TIMEOUT_30S");
    } else if (strcmp(rawCmd, "PING") == 0) {
        if (relayIsOn) {
            lastRelayCmdMs = millis();
        }
        Serial.println("PONG");
    } else if (strcmp(rawCmd, "STATUS") == 0) {
        sendStatus();
    } else if (strcmp(rawCmd, "SKIP_WARMUP") == 0) {
        warmupActive = false;
        Serial.println("INFO:WARMUP_SKIPPED");
    } else {
        Serial.print("ERR:UNKNOWN_CMD:");
        Serial.println(rawCmd);
    }
}

void pollSerial() {
    while (Serial.available() > 0) {
        char c = static_cast<char>(Serial.read());
        if (c == '\n') {
            cmdBuffer[cmdLen] = '\0';
            handleCommand(cmdBuffer);
            cmdLen = 0;
        } else if (c != '\r') {
            if (cmdLen < CMD_BUF_SIZE - 1) {
                cmdBuffer[cmdLen++] = c;
            } else {
                cmdLen = 0;
                Serial.println("ERR:CMD_TOO_LONG");
            }
        }
    }
}

// =======================
// PIR DETECTION & QUICK LIGHTS
// =======================
void pollPir() {
    unsigned long now = millis();

    if (warmupActive) {
        if (now - bootTimeMs >= PIR_WARMUP_MS) {
            warmupActive = false;
            lastRawPirState = digitalRead(PIR_PIN);
            stablePirState = lastRawPirState;
            lastPirChangeMs = now;
            Serial.println("INFO:PIR_WARMUP_COMPLETE");
        }
        return;
    }

    int rawState = digitalRead(PIR_PIN);
    if (rawState != lastRawPirState) {
        lastRawPirState = rawState;
        lastPirChangeMs = now;
    }

    if ((now - lastPirChangeMs) >= DEBOUNCE_MS) {
        if (rawState != stablePirState) {
            stablePirState = rawState;
            if (stablePirState == HIGH) {
                systemAwake = true;
                lastMotionSeenMs = now;
                lastMotionSentMs = now;
                // Quick Lights ON immediately so the Pi camera gets bright illumination!
                if (QUICK_LIGHT_ON_MOTION && !relayIsOn) {
                    setRelay(true, true);
                }
                Serial.println("MOTION");
            } else {
                Serial.println("CLEAR");
            }
        } else if (stablePirState == HIGH && (now - lastMotionSentMs) >= MOTION_RETRIGGER_MS) {
            lastMotionSeenMs = now;
            lastMotionSentMs = now;
            Serial.println("MOTION");
        }
    }
}

// =======================
// SAFETY FAILSAFE, 30s SLEEP & HEARTBEAT
// =======================
void updateTimersAndStatusLed() {
    unsigned long now = millis();

    // Backup local 30s sleep if no motion is seen and Pi didn't already send SLEEP
    if (systemAwake && stablePirState == LOW && (now - lastMotionSeenMs >= IDLE_SLEEP_MS)) {
        enterSleepMode("NO_MOTION_30S");
    }

    // Hard failsafe: turn relay off if Pi 5 crashes/disconnects for 60s
    if (relayIsOn && (now - lastRelayCmdMs >= RELAY_FAILSAFE_MS)) {
        applyRelayOutput(false);
        systemAwake = false;
        Serial.println("RELAY:OFF");
        Serial.println("INFO:RELAY_FAILSAFE_TRIGGERED");
    }

    if (!relayIsOn) {
        unsigned long interval = warmupActive ? 250UL : HEARTBEAT_BLINK_MS;
        if (now - lastBlinkMs >= interval) {
            lastBlinkMs = now;
            blinkState = !blinkState;
            digitalWrite(STATUS_LED_PIN, blinkState ? HIGH : LOW);
        }
    }
}

// =======================
// ARDUINO ENTRY POINTS
// =======================
void setup() {
    // Prevent boot flash on 12V LED fence strip
    uint8_t offLevel = RELAY_ACTIVE_LOW ? HIGH : LOW;
    digitalWrite(RELAY_PIN, offLevel);
    pinMode(RELAY_PIN, OUTPUT);

    pinMode(PIR_PIN, INPUT);
    pinMode(STATUS_LED_PIN, OUTPUT);
    digitalWrite(STATUS_LED_PIN, LOW);

    Serial.begin(SERIAL_BAUD);
    delay(200);

    bootTimeMs = millis();
    lastPirChangeMs = bootTimeMs;
    lastMotionSeenMs = bootTimeMs;

    Serial.println("READY");
    Serial.println("INFO:FARMGUARD_ESP32_V2.0");
    Serial.print("INFO:QUICK_LIGHT=");
    Serial.println(QUICK_LIGHT_ON_MOTION ? "1" : "0");
    Serial.print("INFO:PIR_WARMUP_MS=");
    Serial.println(PIR_WARMUP_MS);

    initGsm();
}

void loop() {
    pollSerial();
    pollPir();
    updateTimersAndStatusLed();
    delay(5);
}
