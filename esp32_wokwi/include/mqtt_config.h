#pragma once

// ============================================================================
// Konfigurasi Terpusat Node ESP32 - Praktikum IoT Minggu 6 (Lab-4)
// Pastikan GROUP_ID, PROJECT_ID, dan NODE_ID konsisten dengan config/mqtt_config.json
// ============================================================================

// Wi-Fi Wokwi Simulator ("Wokwi-GUEST", tanpa password).
// Jika memakai hardware ESP32 fisik, ubah ke SSID & password jaringan lokal Anda.
#define WIFI_SSID "Wokwi-GUEST"
#define WIFI_PASSWORD ""

// Broker MQTT:
// - Wokwi berjalan di cloud/browser dan TIDAK dapat mengakses 127.0.0.1 komputer lokal.
//   Gunakan broker publik (mis. "broker.hivemq.com") dengan GROUP_ID unik agar tidak bentrok.
// - Jika memakai ESP32 fisik pada LAN yang sama dengan Docker Mosquitto, isi IP LAN PC (mis. "192.168.1.10").
#define MQTT_BROKER "broker.hivemq.com"
#define MQTT_PORT 1883

// Identitas Topik Terstruktur: unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/...
// WAJIB ubah GROUP_ID sebelum demonstrasi atau pengujian di broker publik!
#define GROUP_ID "ganti-group-id"
#define PROJECT_ID "lab04-irigasi"
#define NODE_ID "esp32-01"

// Pin Perangkat Keras (Harus konsisten dengan diagram.json)
#define PIN_DHT22 4
#define PIN_SOIL_POT 34
#define PIN_PUMP_LED 26

// Parameter Waktu & MQTT
#define MQTT_BUFFER_SIZE 512
#define MQTT_KEEPALIVE_SEC 10
#define TELEMETRY_INTERVAL_MS 3000UL
#define RECONNECT_INTERVAL_MS 5000UL

// Ambang Logika Otomatis C6 (Peringatan Kering Otomatis)
#define SOIL_DRY_THRESHOLD_PCT 30.0f
// Hysteresis pemulihan (+5%) mencegah alert berulang akibat fluktuasi ADC di sekitar 30%
#define SOIL_RECOVERY_THRESHOLD_PCT 35.0f
