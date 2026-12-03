#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <PubSubClient.h>
#include <ESP32Servo.h>
#include <ArduinoJson.h>
// ===================== Mode Build (Wokwi vs Alat Fisik) =====================
// Diatur otomatis lewat build_flags di platformio.ini:
//   - env:esp32doit-devkit-v1 -> FISHSLIDE_MODE_FISIK=0 (Simulasi Wokwi lengkap)
//   - env:esp32-fisik         -> FISHSLIDE_MODE_FISIK=1 (Alat fisik 4 komponen)
#ifndef FISHSLIDE_MODE_FISIK
#define FISHSLIDE_MODE_FISIK 0
#endif

#if FISHSLIDE_MODE_FISIK == 1
  #define USE_DHT22 0
  #define USE_LIMIT_SWITCH 0
  #define USE_LDR_DIGITAL 1
  #define RAIN_BASAH_NILAI_RENDAH 1
  // Aktifkan tutup otomatis saat cuaca gelap/mendung walau belum hujan
  #define TUTUP_SAAT_GELAP 1
#else
  #define USE_DHT22 1
  #define USE_LIMIT_SWITCH 1
  #define USE_LDR_DIGITAL 0
  #define RAIN_BASAH_NILAI_RENDAH 0
  #define TUTUP_SAAT_GELAP 0
#endif

#if USE_DHT22
#include <DHT.h>
#endif
#include <esp_random.h>
#include <esp_task_wdt.h>
#include <esp_idf_version.h>
#include <Preferences.h>

// ===================== Pemetaan GPIO (Aman Wi-Fi / Non-Strapping) =====================
const uint8_t PIN_RAIN        = 34;  // AO Sensor Hujan / Potensiometer (ADC1_CH6, input-only)
const uint8_t PIN_LDR         = 35;  // DO/AO Modul LDR (input-only, aman saat Wi-Fi aktif)
const uint8_t PIN_SERVO       = 18;  // Servo SG90 (PWM)
#if USE_LIMIT_SWITCH
const uint8_t PIN_LIMIT_OPEN  = 25;  // Pushbutton hijau: limit terbuka
const uint8_t PIN_LIMIT_CLOSE = 26;  // Pushbutton merah: limit tertutup
#endif
#if USE_DHT22
const uint8_t PIN_DHT         = 4;   // DHT22 suhu & kelembapan
#endif
#if FISHSLIDE_MODE_FISIK == 1
const uint8_t PIN_LED         = 2;   // LED built-in biru pada ESP32 DevKit V1
const uint8_t PIN_BOOT_BTN    = 0;   // Tombol fisik bawaan BOOT (GPIO 0) untuk uji respon tombol
#else
const uint8_t PIN_LED         = 27;  // LED indikator eksternal pada Wokwi
#endif

// ===================== Identitas perangkat =====================
const char* DEVICE_ID = "fishslide-node01";

// ===================== Konfigurasi jaringan =====================
#if FISHSLIDE_MODE_FISIK == 1
const char* WIFI_SSID    = "GANTI_NAMA_WIFI";      // Isi nama Wi-Fi/hotspot Anda
const char* WIFI_PASS    = "GANTI_PASSWORD_WIFI";  // Isi password Wi-Fi/hotspot Anda
#else
const char* WIFI_SSID    = "Wokwi-GUEST";          // Jaringan simulasi Wokwi
const char* WIFI_PASS    = "";
#endif
const int   WIFI_CHANNEL = 6;

const char*    MQTT_HOST = "broker.hivemq.com";  // Broker publik (hanya untuk uji)
const uint16_t MQTT_PORT = 1883;
// Topik resmi Kelompok 16
const char* TOPIC_PREFIX = "unib/fishslide/kelompok16/node01";

// Penerima uji HTTP; nanti diganti ke backend-api (Tahap 8)
const char* HTTP_URL = "http://httpbin.org/post";

const unsigned long WIFI_RETRY_MS = 15000;
const unsigned long MQTT_RETRY_MS = 5000;
const unsigned long HTTP_INTERVAL_MS = 10000;

// ===================== Konfigurasi sensor =====================
const int ADC_MAX = 4095;
// Mode Wokwi analog: ubah ke false jika saat uji terang membuat nilai ADC NAIK
const bool LDR_TERANG_NILAI_RENDAH = true;
// Modul LDR 3-pin LM393 fisik: DO bernilai LOW saat terang, HIGH saat gelap/mendung
const bool LDR_TERANG_ACTIVE_LOW   = true;
#if USE_DHT22
const float DHT_INVALID = -999.0;  // Penanda pembacaan DHT gagal
#endif

#if RAIN_BASAH_NILAI_RENDAH
// Kalibrasi dua titik terbalik sensor hujan fisik (FC-37/YL-83 AO -> GPIO 34, 3.3V)
// Cek nilai aktual "rain_mv" di Serial Monitor saat kering & basah, lalu sesuaikan jika perlu
const int RAIN_MV_KERING = 3050;  // Tegangan mV saat papan kering (0% hujan; terukur ~3155 mV)
const int RAIN_MV_BASAH  = 1200;  // Tegangan mV saat papan basah penuh (100% hujan; terukur ~1766 mV saat tetesan)
const int RAIN_FILTER_N  = 5;     // Moving average 5 sampel untuk redam noise ADC
#endif

// ===================== Ambang logika otomatis =====================
const int RAIN_ON_PCT     = 30;
const int RAIN_OFF_PCT    = 20;
const int LIGHT_OPEN_PCT  = 40;
#if USE_DHT22
const int HUMIDITY_HIGH_PCT = 85;  // Kelembapan tinggi: tutup penutup
#endif
const unsigned long RAIN_CLEAR_MS = 5000;  // Simulasi; alat nyata: beberapa menit

// ===================== Konfigurasi waktu dan servo =====================
const unsigned long WDT_TIMEOUT_S         = 10;   // Watchdog: auto-reset jika hang > 10 detik
const unsigned long INTERVAL_SENSOR_MS    = 500;
#if USE_DHT22
const unsigned long INTERVAL_DHT_MS       = 2000; // DHT22 butuh minimal 2 detik antar pembacaan
#endif
const unsigned long INTERVAL_TELEMETRI_MS = 1000;
const unsigned long INTERVAL_SERVO_MS     = 15;
#if USE_LIMIT_SWITCH
const unsigned long DEBOUNCE_MS           = 30;
const unsigned long LIMIT_TIMEOUT_MS      = 8000;
#endif
#if FISHSLIDE_MODE_FISIK == 1
const int SERVO_ANGLE_OPEN   = 10;   // Sudut aman terbuka untuk SG90 fisik (hindari hard-stop 0 deg)
const int SERVO_ANGLE_CLOSED = 100;  // Sesuaikan dengan mekanik penutup Anda
#else
const int SERVO_ANGLE_OPEN   = 0;
const int SERVO_ANGLE_CLOSED = 90;
#endif

// ===================== Status sistem =====================
enum StatusPenutup { ST_BERGERAK, ST_TERBUKA, ST_TERTUTUP, ST_FAULT };

const char* namaStatus(StatusPenutup s) {
  switch (s) {
    case ST_BERGERAK: return "MOVING";
    case ST_TERBUKA:  return "OPEN";
    case ST_TERTUTUP: return "CLOSED";
    default:          return "FAULT";
  }
}

#if USE_LIMIT_SWITCH
// Tombol dengan debounce (aktif LOW karena INPUT_PULLUP)
struct Tombol {
  uint8_t pin;
  bool rawTerakhir;
  bool stabil;            // true = sedang ditekan
  unsigned long tUbah;
};

Tombol limitBuka  = { PIN_LIMIT_OPEN,  false, false, 0 };
Tombol limitTutup = { PIN_LIMIT_CLOSE, false, false, 0 };

void updateTombol(Tombol& t, unsigned long now) {
  bool raw = (digitalRead(t.pin) == LOW);
  if (raw != t.rawTerakhir) {
    t.rawTerakhir = raw;
    t.tUbah = now;
  }
  if (now - t.tUbah >= DEBOUNCE_MS) {
    t.stabil = raw;
  }
}
#endif

// ===================== Objek & filter sensor =====================
#if USE_DHT22
DHT dht(PIN_DHT, DHT22);
#endif

#if RAIN_BASAH_NILAI_RENDAH
uint32_t rainBufferMv[RAIN_FILTER_N] = {0};
int rainFilterIdx = 0;
bool rainFilterPenuh = false;
uint32_t rainMv = 0;

uint32_t bacaRainMilliVoltsTerfilter() {
  uint32_t mvMentah = analogReadMilliVolts(PIN_RAIN);
  rainBufferMv[rainFilterIdx] = mvMentah;
  rainFilterIdx = (rainFilterIdx + 1) % RAIN_FILTER_N;
  if (rainFilterIdx == 0) rainFilterPenuh = true;

  int jumlahSampel = rainFilterPenuh ? RAIN_FILTER_N : rainFilterIdx;
  uint64_t total = 0;
  for (int i = 0; i < jumlahSampel; i++) total += rainBufferMv[i];
  return (uint32_t)(total / jumlahSampel);
}
#endif

// ===================== Penyimpanan persistensi (NVS) =====================
Preferences prefs;

// ===================== Variabel =====================
Servo penutup;
int servoAngle  = SERVO_ANGLE_OPEN;
int servoTarget = SERVO_ANGLE_OPEN;
unsigned long tSensorTerakhir    = 0;
unsigned long tTelemetriTerakhir = 0;
unsigned long tServoTerakhir     = 0;
unsigned long tLedTerakhir       = 0;

bool modeOtomatis    = true;
bool modeBlockingDemo = false;  // false = NON_BLOCKING (millis), true = BLOCKING (delay 2000ms)
bool hujanTerdeteksi = false;
bool redaAktif       = false;
unsigned long tRedaMulai = 0;

#if FISHSLIDE_MODE_FISIK == 1
bool bootBtnSebelum = HIGH;
unsigned long tBootBtn = 0;
#endif

StatusPenutup status = ST_TERBUKA;
StatusPenutup statusSebelumnya = ST_TERBUKA;
bool terkonfirmasi = true;
bool sudahTiba = true;
unsigned long tTiba = 0;
bool ledState = false;

int rainRaw = 0, ldrRaw = 0;
int rainPct = 0, terangPct = 0;
#if USE_DHT22
float suhuC = DHT_INVALID;         // Suhu Celsius dari DHT22
float kelembabanPct = DHT_INVALID;  // Kelembapan relatif (%) dari DHT22
unsigned long tDhtTerakhir = 0;
#endif
unsigned long nomorPaket = 0;

// Jaringan
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
bool wifiTerhubung = false;
bool mqttTerhubung = false;
unsigned long tWifiCoba = 0;
unsigned long tMqttCoba = 0;
unsigned long tHttpTerakhir = 0;
char clientId[32];
char topicTelemetry[64], topicEvent[64], topicStatus[64], topicCmd[64];
char jsonTelemetri[512] = "";   // Telemetri terakhir, dipakai juga oleh HTTP POST

// ===================== Keluaran JSON =====================
// Event: tampil di Serial dan dipublikasikan ke MQTT (jika terhubung)
void keluarkanEvent(JsonDocument& doc) {
  char buf[256];
  serializeJson(doc, buf, sizeof(buf));
  Serial.println(buf);
  if (mqtt.connected()) mqtt.publish(topicEvent, buf);
}

// Field "detail" boleh nullptr
void kirimEvent(const char* event, const char* detail) {
  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["type"] = "event";
  doc["uptime_ms"] = millis();
  doc["event"] = event;
  if (detail) doc["detail"] = detail;
  keluarkanEvent(doc);
}

void kirimStatusChange(StatusPenutup dari, StatusPenutup ke, unsigned long now) {
  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["type"] = "event";
  doc["uptime_ms"] = now;
  doc["event"] = "status_change";
  doc["from"] = namaStatus(dari);
  doc["to"] = namaStatus(ke);
  keluarkanEvent(doc);
}

void kirimTelemetri() {
  JsonDocument doc;
  doc["device_id"] = DEVICE_ID;
  doc["type"] = "telemetry";
  doc["seq"] = ++nomorPaket;
  doc["uptime_ms"] = millis();
  doc["mode"] = modeOtomatis ? "AUTO" : "MANUAL";
  doc["exec_mode"] = modeBlockingDemo ? "BLOCKING" : "NON_BLOCKING";

  JsonObject sensor = doc["sensor"].to<JsonObject>();
  sensor["rain_raw"]  = rainRaw;
#if RAIN_BASAH_NILAI_RENDAH
  sensor["rain_mv"]   = rainMv;
#endif
  sensor["rain_pct"]  = rainPct;
  sensor["ldr_raw"]   = ldrRaw;
  sensor["light_pct"] = terangPct;
  sensor["raining"]   = hujanTerdeteksi;
#if USE_DHT22
  if (suhuC != DHT_INVALID) {
    sensor["temp_c"]    = serialized(String(suhuC, 1));
    sensor["humidity"]  = serialized(String(kelembabanPct, 1));
  }
#endif

  JsonObject cover = doc["cover"].to<JsonObject>();
  cover["status"]       = namaStatus(status);
  cover["servo_angle"]  = servoAngle;
  cover["servo_target"] = servoTarget;
#if USE_LIMIT_SWITCH
  cover["limit_open"]   = limitBuka.stabil;
  cover["limit_closed"] = limitTutup.stabil;
#else
  cover["limit_open"]   = false;
  cover["limit_closed"] = false;
#endif

  serializeJson(doc, jsonTelemetri, sizeof(jsonTelemetri));
  Serial.println(jsonTelemetri);
  if (mqtt.connected()) mqtt.publish(topicTelemetry, jsonTelemetri);
}

// ===================== Servo =====================
void setTarget(int sudut, const char* alasan) {
  if (servoTarget == sudut) return;
  servoTarget = sudut;
  terkonfirmasi = false;
  sudahTiba = false;
  kirimEvent(sudut == SERVO_ANGLE_CLOSED ? "cover_close" : "cover_open", alasan);
}

void updateServo() {
  if (servoAngle == servoTarget) return;
  servoAngle += (servoTarget > servoAngle) ? 1 : -1;
  penutup.write(servoAngle);
}

// ===================== Perintah (Serial dan MQTT) =====================
void simpanMode() {
  prefs.putBool("auto", modeOtomatis);
}

void jalankanPerintah(char cmd, const char* sumber) {
  if (cmd == 'a') {
    modeOtomatis = true;
    simpanMode();
    kirimEvent("mode_change", "AUTO");
  } else if (cmd == 'o') {
    modeOtomatis = false;
    simpanMode();
    kirimEvent("mode_change", "MANUAL");
    if (status == ST_FAULT && servoTarget == SERVO_ANGLE_OPEN) {
      sudahTiba = false;
      terkonfirmasi = false;
      status = ST_BERGERAK;
      kirimEvent("fault_retry", "open");
    } else {
      setTarget(SERVO_ANGLE_OPEN, sumber);
    }
  } else if (cmd == 'c') {
    modeOtomatis = false;
    simpanMode();
    kirimEvent("mode_change", "MANUAL");
    if (status == ST_FAULT && servoTarget == SERVO_ANGLE_CLOSED) {
      sudahTiba = false;
      terkonfirmasi = false;
      status = ST_BERGERAK;
      kirimEvent("fault_retry", "close");
    } else {
      setTarget(SERVO_ANGLE_CLOSED, sumber);
    }
  } else if (cmd == 'b') {
    modeBlockingDemo = true;
    kirimEvent("exec_mode", "BLOCKING");
  } else if (cmd == 'n') {
    modeBlockingDemo = false;
    kirimEvent("exec_mode", "NON_BLOCKING");
  }
}

void tampilkanMenuSerial() {
  Serial.println(F("\n--- [Menu Perintah FishSlide] ---"));
  Serial.println(F("  o / O : Buka penutup (Mode Manual)"));
  Serial.println(F("  c / C : Tutup penutup (Mode Manual)"));
  Serial.println(F("  a / A : Kembalikan ke Mode Otomatis"));
  Serial.println(F("  b / B : Aktifkan Demo BLOCKING (delay 2000 ms)"));
  Serial.println(F("  n / N : Kembalikan ke NON-BLOCKING (millis)"));
  Serial.println(F("  ? / h : Tampilkan bantuan ini"));
  Serial.println(F("---------------------------------\n"));
}

void bacaPerintahSerial() {
  while (Serial.available() > 0) {
    char cmd = tolower(Serial.read());
    if (cmd == '\r' || cmd == '\n' || cmd == ' ') continue;
    if (cmd == '?' || cmd == 'h') {
      tampilkanMenuSerial();
    } else {
      jalankanPerintah(cmd, "serial_command");
    }
  }
}

// Dipanggil PubSubClient saat ada pesan di topik cmd
void onMqttMessage(char* topic, byte* payload, unsigned int len) {
  char buf[24];
  if (len >= sizeof(buf)) len = sizeof(buf) - 1;
  memcpy(buf, payload, len);
  buf[len] = '\0';

  // Hapus karakter whitespace/newline di akhir pesan
  while (len > 0 && (buf[len - 1] == '\r' || buf[len - 1] == '\n' || buf[len - 1] == ' ' || buf[len - 1] == '\t')) {
    buf[--len] = '\0';
  }

  // Lewati whitespace di awal pesan
  char* msg = buf;
  while (*msg == ' ' || *msg == '\t' || *msg == '\r' || *msg == '\n') {
    msg++;
  }

  // Konversi pesan ke huruf kecil
  for (char* p = msg; *p; p++) {
    *p = tolower((unsigned char)*p);
  }

  if (strcmp(msg, "open") == 0 || strcmp(msg, "o") == 0)            jalankanPerintah('o', "mqtt_command");
  else if (strcmp(msg, "close") == 0 || strcmp(msg, "c") == 0)      jalankanPerintah('c', "mqtt_command");
  else if (strcmp(msg, "auto") == 0 || strcmp(msg, "a") == 0)       jalankanPerintah('a', "mqtt_command");
  else if (strcmp(msg, "blocking") == 0 || strcmp(msg, "b") == 0)   jalankanPerintah('b', "mqtt_command");
  else if (strcmp(msg, "nonblocking") == 0 || strcmp(msg, "n") == 0) jalankanPerintah('n', "mqtt_command");
  else kirimEvent("mqtt_cmd_ignored", msg);
}

// ===================== Logika otomatis =====================
void evaluasiOtomatis(unsigned long now) {
  if (rainPct >= RAIN_ON_PCT) {
    hujanTerdeteksi = true;
    redaAktif = false;
    setTarget(SERVO_ANGLE_CLOSED, "rain_detected");
    return;
  }

  if (hujanTerdeteksi) {
    if (rainPct <= RAIN_OFF_PCT) {
      if (!redaAktif) {
        redaAktif = true;
        tRedaMulai = now;
        kirimEvent("rain_easing", "waiting_confirmation");
      }
      if (now - tRedaMulai >= RAIN_CLEAR_MS) {
        hujanTerdeteksi = false;
        redaAktif = false;
        kirimEvent("rain_stopped", nullptr);
      }
    } else {
      redaAktif = false;
    }
  }

  if (!hujanTerdeteksi && terangPct >= LIGHT_OPEN_PCT) {
#if USE_DHT22
    // Cek juga kelembapan: jika terlalu tinggi, tetap tutup
    if (kelembabanPct != DHT_INVALID && kelembabanPct >= HUMIDITY_HIGH_PCT) {
      setTarget(SERVO_ANGLE_CLOSED, "humidity_high");
      return;
    }
#endif
    setTarget(SERVO_ANGLE_OPEN, "rain_stopped_and_bright");
  }
#if TUTUP_SAAT_GELAP
  else if (!hujanTerdeteksi && terangPct < LIGHT_OPEN_PCT) {
    setTarget(SERVO_ANGLE_CLOSED, "dark_or_cloudy");
  }
#endif
}

// ===================== Status berdasarkan limit switch =====================
void updateStatus(unsigned long now) {
#if USE_LIMIT_SWITCH
  if (limitBuka.stabil && limitTutup.stabil) {
    status = ST_FAULT;
    return;
  }

  if (servoAngle != servoTarget) {
    status = ST_BERGERAK;
    sudahTiba = false;
    return;
  }

  if (!sudahTiba) {
    sudahTiba = true;
    tTiba = now;
  }

  bool limitTarget = (servoTarget == SERVO_ANGLE_CLOSED) ? limitTutup.stabil
                                                         : limitBuka.stabil;
  if (limitTarget) terkonfirmasi = true;

  if (terkonfirmasi) {
    status = (servoTarget == SERVO_ANGLE_CLOSED) ? ST_TERTUTUP : ST_TERBUKA;
  } else if (now - tTiba >= LIMIT_TIMEOUT_MS) {
    status = ST_FAULT;
  } else {
    status = ST_BERGERAK;
  }
#else
  // Tanpa limit switch fisik: posisi langsung dikonfirmasi saat sudut servo mencapai target
  if (servoAngle != servoTarget) {
    status = ST_BERGERAK;
    sudahTiba = false;
    return;
  }
  sudahTiba = true;
  terkonfirmasi = true;
  status = (servoTarget == SERVO_ANGLE_CLOSED) ? ST_TERTUTUP : ST_TERBUKA;
#endif
}

// ===================== LED non-blocking =====================
void updateLed(unsigned long now) {
  switch (status) {
    case ST_TERBUKA:
      digitalWrite(PIN_LED, LOW);
      ledState = false;
      break;
    case ST_TERTUTUP:
      digitalWrite(PIN_LED, HIGH);
      ledState = true;
      break;
    default: {
      unsigned long periode = (status == ST_FAULT) ? 100 : 300;
      if (now - tLedTerakhir >= periode) {
        tLedTerakhir = now;
        ledState = !ledState;
        digitalWrite(PIN_LED, ledState);
      }
    }
  }
}

// ===================== Pembacaan sensor =====================
#if USE_DHT22
void prosesDHT(unsigned long now) {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t)) suhuC = t;
  if (!isnan(h)) kelembabanPct = h;
}
#endif

void prosesSensor(unsigned long now) {
  rainRaw = analogRead(PIN_RAIN);
#if RAIN_BASAH_NILAI_RENDAH
  rainMv = bacaRainMilliVoltsTerfilter();
  float rainFloat = (float)(RAIN_MV_KERING - (int)rainMv) * 100.0f
                    / (float)(RAIN_MV_KERING - RAIN_MV_BASAH);
  rainPct = constrain((int)lroundf(rainFloat), 0, 100);
#else
  rainPct = constrain(map(rainRaw, 0, ADC_MAX, 0, 100), 0, 100);
#endif

#if USE_LDR_DIGITAL
  ldrRaw = digitalRead(PIN_LDR);
  bool terang = LDR_TERANG_ACTIVE_LOW ? (ldrRaw == LOW) : (ldrRaw == HIGH);
  terangPct = terang ? 100 : 0;
#else
  ldrRaw  = analogRead(PIN_LDR);
  int ldrPct = constrain(map(ldrRaw, 0, ADC_MAX, 0, 100), 0, 100);
  terangPct = constrain(LDR_TERANG_NILAI_RENDAH ? (100 - ldrPct) : ldrPct, 0, 100);
#endif

  if (modeOtomatis) evaluasiOtomatis(now);
}

// ===================== Wi-Fi =====================
bool wifiDikonfigurasi() {
  return strcmp(WIFI_SSID, "GANTI_NAMA_WIFI") != 0 && WIFI_SSID[0] != '\0';
}

void updateWifi(unsigned long now) {
  if (!wifiDikonfigurasi()) return;

  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiTerhubung) {
      wifiTerhubung = true;
      kirimEvent("wifi_connected", WiFi.localIP().toString().c_str());
    }
    return;
  }

  if (wifiTerhubung) {
    wifiTerhubung = false;
    kirimEvent("wifi_lost", nullptr);
  }
  // Coba sambung ulang secara berkala
  if (now - tWifiCoba >= WIFI_RETRY_MS) {
    tWifiCoba = now;
    WiFi.disconnect();
    if (strcmp(WIFI_SSID, "Wokwi-GUEST") == 0) {
      WiFi.begin(WIFI_SSID, WIFI_PASS, WIFI_CHANNEL);
    } else {
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
  }
}

// ===================== MQTT =====================
void updateMqtt(unsigned long now) {
  if (WiFi.status() != WL_CONNECTED) return;

  if (mqtt.connected()) {
    mqtt.loop();
    return;
  }

  if (mqttTerhubung) {
    mqttTerhubung = false;
    kirimEvent("mqtt_lost", nullptr);
  }
  if (now - tMqttCoba < MQTT_RETRY_MS) return;
  tMqttCoba = now;

  // Last Will: broker menerbitkan "offline" jika perangkat putus tiba-tiba
  bool ok = mqtt.connect(clientId, nullptr, nullptr,
                         topicStatus, 1, true, "offline");
  if (ok) {
    mqttTerhubung = true;
    mqtt.publish(topicStatus, "online", true);   // retained
    mqtt.subscribe(topicCmd);
    kirimEvent("mqtt_connected", MQTT_HOST);
  } else {
    char d[16];
    snprintf(d, sizeof(d), "rc=%d", mqtt.state());
    kirimEvent("mqtt_failed", d);
  }
}

// ===================== HTTP POST =====================
// Catatan: pemanggilan HTTPClient bersifat synchronous/blocking
void kirimHttp() {
  if (WiFi.status() != WL_CONNECTED || jsonTelemetri[0] == '\0') return;

  // Hindari blocking HTTP saat servo sedang aktif bergerak agar pergerakan tetap mulus
  if (status == ST_BERGERAK) return;

  HTTPClient http;
  http.setConnectTimeout(1500);
  http.setTimeout(1500);
  http.begin(HTTP_URL);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST((uint8_t*)jsonTelemetri, strlen(jsonTelemetri));
  http.end();

  char d[24];
  snprintf(d, sizeof(d), "code=%d", code);
  kirimEvent("http_post", d);
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);

  // Inisialisasi Watchdog Timer: auto-reset jika loop() hang
#if ESP_IDF_VERSION_MAJOR >= 5
  esp_task_wdt_config_t wdtConfig = {
    .timeout_ms = (uint32_t)(WDT_TIMEOUT_S * 1000UL),
    .idle_core_mask = 0,
    .trigger_panic = true
  };
  if (esp_task_wdt_init(&wdtConfig) == ESP_ERR_INVALID_STATE) {
    esp_task_wdt_reconfigure(&wdtConfig);
  }
#else
  esp_task_wdt_init(WDT_TIMEOUT_S, true);
#endif
  esp_task_wdt_add(NULL);

  // Muat preferensi mode terakhir dari NVS (Non-Volatile Storage)
  prefs.begin("fishslide", false);
  modeOtomatis = prefs.getBool("auto", true);  // Default: AUTO

  pinMode(PIN_RAIN, INPUT);
  pinMode(PIN_LDR, INPUT);
  analogSetPinAttenuation(PIN_RAIN, ADC_11db);
#if USE_LIMIT_SWITCH
  pinMode(PIN_LIMIT_OPEN,  INPUT_PULLUP);
  pinMode(PIN_LIMIT_CLOSE, INPUT_PULLUP);
#endif
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, LOW);
#if FISHSLIDE_MODE_FISIK == 1
  pinMode(PIN_BOOT_BTN, INPUT_PULLUP);
#endif

  ESP32PWM::allocateTimer(0);
  penutup.setPeriodHertz(50);
  penutup.attach(PIN_SERVO, 500, 2400);
  penutup.write(servoAngle);

#if USE_DHT22
  // Inisialisasi DHT22
  dht.begin();
#endif

  // Susun nama topik dan Client ID unik
  snprintf(topicTelemetry, sizeof(topicTelemetry), "%s/telemetry", TOPIC_PREFIX);
  snprintf(topicEvent,     sizeof(topicEvent),     "%s/event",     TOPIC_PREFIX);
  snprintf(topicStatus,    sizeof(topicStatus),    "%s/status",    TOPIC_PREFIX);
  snprintf(topicCmd,       sizeof(topicCmd),       "%s/cmd",       TOPIC_PREFIX);
  snprintf(clientId, sizeof(clientId), "fishslide-%08lx", (unsigned long)esp_random());

  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onMqttMessage);
  mqtt.setBufferSize(512);
  mqtt.setSocketTimeout(3);

  WiFi.mode(WIFI_STA);
  if (wifiDikonfigurasi()) {
    if (strcmp(WIFI_SSID, "Wokwi-GUEST") == 0) {
      WiFi.begin(WIFI_SSID, WIFI_PASS, WIFI_CHANNEL);
    } else {
      WiFi.begin(WIFI_SSID, WIFI_PASS);
    }
  } else {
    kirimEvent("wifi_skipped", "WIFI_SSID belum diisi, berjalan mode offline");
  }
  tWifiCoba = millis();

#if FISHSLIDE_MODE_FISIK == 1
  kirimEvent("boot", "FishSlide Kelompok 16 [MODE FISIK]: Rain AO, LDR DO, SG90");
#else
  kirimEvent("boot", "FishSlide Kelompok 16 [MODE WOKWI]: MQTT, HTTP, DHT22");
#endif
}

void loop() {
  unsigned long now = millis();

  // Reset watchdog setiap iterasi loop — jika tidak dipanggil dalam 10s, ESP32 auto-reset
  esp_task_wdt_reset();

#if USE_LIMIT_SWITCH
  updateTombol(limitBuka, now);
  updateTombol(limitTutup, now);
#endif

  if (now - tSensorTerakhir >= INTERVAL_SENSOR_MS) {
    tSensorTerakhir = now;
    prosesSensor(now);
  }

#if USE_DHT22
  // DHT22 memerlukan interval minimal 2 detik
  if (now - tDhtTerakhir >= INTERVAL_DHT_MS) {
    tDhtTerakhir = now;
    prosesDHT(now);
  }
#endif

  if (now - tServoTerakhir >= INTERVAL_SERVO_MS) {
    tServoTerakhir = now;
    updateServo();
  }

  updateStatus(now);
  updateLed(now);

  if (status != statusSebelumnya) {
    kirimStatusChange(statusSebelumnya, status, now);
    statusSebelumnya = status;
  }

  updateWifi(now);
  updateMqtt(now);

  if (now - tTelemetriTerakhir >= INTERVAL_TELEMETRI_MS) {
    tTelemetriTerakhir = now;
    kirimTelemetri();
  }

  if (now - tHttpTerakhir >= HTTP_INTERVAL_MS) {
    tHttpTerakhir = now;
    kirimHttp();
  }

  bacaPerintahSerial();

#if FISHSLIDE_MODE_FISIK == 1
  bool bootBtn = digitalRead(PIN_BOOT_BTN);
  if (bootBtn == LOW && bootBtnSebelum == HIGH && (now - tBootBtn >= 50)) {
    tBootBtn = now;
    kirimEvent("boot_button", modeBlockingDemo ? "BLOCKING" : "NON_BLOCKING");
  }
  bootBtnSebelum = bootBtn;
#endif

  // Demo Lab-0 Minggu 1: bila mode BLOCKING aktif, hentikan CPU 2000 ms tiap siklus
  if (modeBlockingDemo) {
    delay(2000);
  }
}