/*
 * LAB-1 IoT — Sistem Monitoring Kelembapan Tanah + Suhu
 * ======================================================
 * Pin Assignment (semua pin aman):
 *   GPIO 34  — Sensor kelembapan tanah (ADC1_CH6, input-only)
 *   GPIO  4  — DHT22 (sensor suhu & kelembapan udara)
 *   GPIO 15  — LED Hijau  (tanah lembap / aman)
 *   GPIO 18  — PWM Kipas
 *   GPIO 26  — Relay pompa air
 *   GPIO 27  — LED Merah  (tanah kering / bahaya)
 *   GPIO 25  — LED Biru   (kipas aktif)
 *   GPIO 33  — Push Button (toggle mode manual/otomatis)
 */

#include <Arduino.h>
#include <DHT.h>

// ======================= PIN CONFIGURATION =======================
const uint8_t PIN_SOIL     = 34;   // ADC1 — soil moisture sensor
const uint8_t PIN_DHT      = 4;    // DHT22 sensor suhu & kelembapan
const uint8_t PIN_LED_OK   = 15;   // LED hijau  — tanah lembap
const uint8_t PIN_FAN_PWM  = 18;   // PWM kipas
const uint8_t PIN_RELAY    = 26;   // Relay pompa air
const uint8_t PIN_LED_WARN = 27;   // LED merah  — tanah kering
const uint8_t PIN_LED_FAN  = 25;   // LED biru   — kipas aktif
const uint8_t PIN_BUTTON   = 33;   // Push button — toggle mode

// ===================== DHT CONFIGURATION =========================
#define DHTTYPE DHT22
DHT dht(PIN_DHT, DHTTYPE);
uint32_t lastDHTRead = 0;
const uint32_t DHT_INTERVAL = 2000;  // DHT22 min 2 detik
float lastTemp = 0.0;
float lastHumi = 0.0;

// ===================== PWM CONFIGURATION =========================
const uint32_t PWM_FREQ       = 5000;
const uint8_t  PWM_RESOLUTION = 8;

// ================== MOVING AVERAGE FILTER ========================
const uint8_t WINDOW_SIZE = 10;
uint16_t readings[WINDOW_SIZE];
uint8_t  readIndex  = 0;
uint32_t totalSum   = 0;
bool     bufferFull = false;

// ================ HYSTERESIS THRESHOLDS ==========================
const float HYST_ON  = 30.0;   // Relay ON  jika kelembapan < 30%
const float HYST_OFF = 60.0;   // Relay OFF jika kelembapan > 60%

// =================== DRY-RUN SAFETY (C6) =========================
const uint16_t DRY_RUN_RAW_MIN   = 100;
const uint32_t DRY_RUN_MS        = 5000;
bool           dryRunLockout     = false;
uint32_t       dryRunStartMillis = 0;

// =================== STATE =======================================
bool relayState   = false;
bool manualMode   = false;
bool lastBtnState = HIGH;
uint32_t lastDebounce = 0;
const uint32_t DEBOUNCE_MS = 200;

// =================== COUNTERS ====================================
uint32_t relaySwitchCount = 0;

// ===================== HELPER FUNCTIONS ==========================

float movingAverageAdd(uint16_t newVal) {
    totalSum -= readings[readIndex];
    readings[readIndex] = newVal;
    totalSum += newVal;
    readIndex = (readIndex + 1) % WINDOW_SIZE;
    if (readIndex == 0) bufferFull = true;
    uint8_t count = bufferFull ? WINDOW_SIZE : readIndex;
    return (float)totalSum / count;
}

float mapMoisture(float avgADC) {
    float pct = (1.0 - (avgADC / 4095.0)) * 100.0;
    if (pct < 0.0)   pct = 0.0;
    if (pct > 100.0)  pct = 100.0;
    return pct;
}

/**
 * PWM kipas: gabungan kelembapan tanah + suhu udara (dari DHT22).
 * Kipas mati jika tanah cukup basah (> 80%).
 * Semakin kering & semakin panas → kipas semakin kencang.
 */
uint8_t computeFanPWM(float moisturePct, float temperature) {
    // Kipas mati jika tanah sudah basah
    if (moisturePct > 80.0) return 0;

    // Skala: 0% moisture → PWM 255, 80% moisture → PWM 0
    float basePWM = (80.0 - moisturePct) / 80.0 * 200.0;

    // Bonus PWM dari suhu (jika > 30°C, tambah hingga 55)
    float tempBonus = 0.0;
    if (temperature > 30.0) {
        tempBonus = (temperature - 30.0) * 5.5;
        if (tempBonus > 55.0) tempBonus = 55.0;
    }

    int pwm = (int)(basePWM + tempBonus);
    if (pwm < 0)   pwm = 0;
    if (pwm > 255) pwm = 255;
    return (uint8_t)pwm;
}

void hysteresisRelay(float moisturePct) {
    bool prevState = relayState;
    if (!relayState && moisturePct < HYST_ON) {
        relayState = true;
    } else if (relayState && moisturePct > HYST_OFF) {
        relayState = false;
    }
    if (prevState != relayState) relaySwitchCount++;
}

void dryRunCheck(uint16_t rawADC) {
    if (rawADC < DRY_RUN_RAW_MIN) {
        if (dryRunStartMillis == 0) {
            dryRunStartMillis = millis();
        } else if (millis() - dryRunStartMillis >= DRY_RUN_MS) {
            dryRunLockout = true;
            relayState    = false;
        }
    } else {
        dryRunStartMillis = 0;
        dryRunLockout     = false;
    }
}

void checkButton() {
    bool btnState = digitalRead(PIN_BUTTON);
    if (btnState == LOW && lastBtnState == HIGH &&
        (millis() - lastDebounce > DEBOUNCE_MS)) {
        manualMode = !manualMode;
        lastDebounce = millis();
        Serial.printf(">> Mode: %s\n", manualMode ? "MANUAL" : "OTOMATIS");
    }
    lastBtnState = btnState;
}

/**
 * Baca DHT22 hanya setiap 2 detik (minimum interval sensor).
 */
void readDHT() {
    if (millis() - lastDHTRead >= DHT_INTERVAL) {
        float t = dht.readTemperature();
        float h = dht.readHumidity();
        if (!isnan(t)) lastTemp = t;
        if (!isnan(h)) lastHumi = h;
        lastDHTRead = millis();
    }
}

// ========================= SETUP =================================
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n=== LAB-1 IoT: Monitoring Kelembapan Tanah ===");

    pinMode(PIN_SOIL,     INPUT);
    pinMode(PIN_LED_OK,   OUTPUT);
    pinMode(PIN_LED_WARN, OUTPUT);
    pinMode(PIN_LED_FAN,  OUTPUT);
    pinMode(PIN_RELAY,    OUTPUT);
    pinMode(PIN_BUTTON,   INPUT_PULLUP);
    digitalWrite(PIN_RELAY, LOW);

    dht.begin();

    // PWM setup (Arduino ESP32 v3.x)
    ledcAttach(PIN_FAN_PWM, PWM_FREQ, PWM_RESOLUTION);
    ledcWrite(PIN_FAN_PWM, 0);

    memset(readings, 0, sizeof(readings));
    Serial.println("Setup selesai.\n");
}

// ========================== LOOP =================================
void loop() {
    checkButton();

    // 1. Baca sensor tanah
    uint16_t rawADC = analogRead(PIN_SOIL);
    float avgADC = movingAverageAdd(rawADC);
    float moisturePct = mapMoisture(avgADC);

    // 2. Baca DHT22 (setiap 2 detik)
    readDHT();

    // 3. Dry-Run Safety (C6)
    dryRunCheck(rawADC);

    // 4. Kontrol relay (hanya di mode otomatis)
    if (!manualMode && !dryRunLockout) {
        hysteresisRelay(moisturePct);
    }

    // 5. Aktuasi relay
    digitalWrite(PIN_RELAY, relayState ? HIGH : LOW);

    // 6. PWM kipas (gabungan moisture + suhu)
    uint8_t fanPWM = computeFanPWM(moisturePct, lastTemp);
    ledcWrite(PIN_FAN_PWM, fanPWM);

    // 7. LED indikator
    if (moisturePct >= HYST_OFF) {
        digitalWrite(PIN_LED_OK,   HIGH);
        digitalWrite(PIN_LED_WARN, LOW);
    } else if (moisturePct < HYST_ON) {
        digitalWrite(PIN_LED_OK,   LOW);
        digitalWrite(PIN_LED_WARN, HIGH);
    } else {
        bool blink = (millis() / 500) % 2 == 0;
        digitalWrite(PIN_LED_OK,   blink);
        digitalWrite(PIN_LED_WARN, !blink);
    }
    digitalWrite(PIN_LED_FAN, fanPWM > 0 ? HIGH : LOW);

    // 8. Serial output (JSON)
    Serial.printf("{\"sen\":%d,\"moisture\":%.1f,"
                  "\"temp\":%.1f,\"humi\":%.1f,"
                  "\"fan_pwm\":%d,\"pump_on\":%s,"
                  "\"relay_switches\":%lu,"
                  "\"ctrl_mode\":\"%s\"",
                  rawADC, moisturePct,
                  lastTemp, lastHumi,
                  fanPWM,
                  relayState ? "true" : "false",
                  relaySwitchCount,
                  manualMode ? "MANUAL" : "AUTO");
    if (dryRunLockout) Serial.print(",\"dry_run_lockout\":true");
    Serial.println("}");

    delay(200);
}
