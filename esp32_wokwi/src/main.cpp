#include <Arduino.h>
#include <DHT.h>
#include <PubSubClient.h>
#include <WiFi.h>

#include "mqtt_config.h"

// Objek sensor & jaringan
DHT dht(PIN_DHT22, DHT22);
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);

// Topik MQTT terstruktur: unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/...
String topicTelemetry;
String topicStatus;
String topicCmdPump;
String topicAlert;

// State aktuator & logika C6
bool remotePumpCmd = false;
bool pumpActive = false;
bool dryAlertLatched = false;
bool pendingDryAlertPublish = false;

// State timer non-blocking
unsigned long lastReconnectAttemptMs = 0;
unsigned long lastTelemetryMs = 0;
unsigned long lastSensorSampleMs = 0;
unsigned long telemetrySeq = 0;

// Nilai pembacaan sensor terbaru
float latestTempC = 0.0f;
float latestHumidityPct = 0.0f;
float latestSoilMoisturePct = 50.0f;

void buildTopics() {
    String base = String("unib/") + GROUP_ID + "/" + PROJECT_ID + "/" + NODE_ID;
    topicTelemetry = base + "/telemetry";
    topicStatus = base + "/status";
    topicCmdPump = base + "/cmd/pump";
    topicAlert = base + "/alert";
}

float readSoilMoisturePct() {
    int raw = analogRead(PIN_SOIL_POT);
    // ESP32 ADC 12-bit: 0..4095 dipetakan ke 0.0%..100.0%
    float pct = (static_cast<float>(raw) / 4095.0f) * 100.0f;
    if (pct < 0.0f) pct = 0.0f;
    if (pct > 100.0f) pct = 100.0f;
    return pct;
}

void applyPumpOutput(bool active) {
    if (pumpActive != active) {
        pumpActive = active;
        digitalWrite(PIN_PUMP_LED, pumpActive ? HIGH : LOW);
        Serial.printf("[PUMP] Status pompa/LED (GPIO %d) -> %s\n",
                      PIN_PUMP_LED, pumpActive ? "ON" : "OFF");
    }
}

void ensureWifiConnectedNonBlocking() {
    if (WiFi.status() == WL_CONNECTED) {
        return;
    }
    static unsigned long lastWifiTryMs = 0;
    unsigned long now = millis();
    if (now - lastWifiTryMs >= 5000UL || lastWifiTryMs == 0) {
        lastWifiTryMs = now;
        Serial.printf("[WIFI] Menghubungkan ke %s...\n", WIFI_SSID);
        WiFi.mode(WIFI_STA);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    }
}

void mqttCallback(char* topic, byte* payload, unsigned int length) {
    String msg;
    msg.reserve(length + 1);
    for (unsigned int i = 0; i < length; i++) {
        msg += static_cast<char>(payload[i]);
    }
    msg.trim();
    String upper = msg;
    upper.toUpperCase();

    Serial.printf("[MQTT-RX] Topic=%s | Payload=%s\n", topic, msg.c_str());

    if (String(topic) == topicCmdPump) {
        if (upper == "ON" || upper.indexOf("\"ON\"") >= 0) {
            remotePumpCmd = true;
            Serial.println("[CMD] Perintah jarak jauh: POMPA ON");
        } else if (upper == "OFF" || upper.indexOf("\"OFF\"") >= 0) {
            remotePumpCmd = false;
            if (dryAlertLatched) {
                Serial.println("[CMD] Perintah OFF diterima, tetapi tanah masih kering (<30%). Fail-safe lokal menjaga pompa tetap ON!");
            } else {
                Serial.println("[CMD] Perintah jarak jauh: POMPA OFF");
            }
        } else {
            Serial.printf("[CMD] Payload tidak dikenal (gunakan ON/OFF): %s\n", msg.c_str());
        }

        // Prioritas keselamatan lokal (C6): tanah kering selalu menjaga pompa tetap menyala
        bool targetState = dryAlertLatched ? true : remotePumpCmd;
        applyPumpOutput(targetState);
    }
}

bool reconnectMqttNonBlocking() {
    if (WiFi.status() != WL_CONNECTED) {
        return false;
    }
    unsigned long now = millis();
    if (now - lastReconnectAttemptMs < RECONNECT_INTERVAL_MS && lastReconnectAttemptMs != 0) {
        return false;
    }
    lastReconnectAttemptMs = now;

    String clientId = String("unib-") + GROUP_ID + "-" + NODE_ID;
    char lwtMsg[160];
    snprintf(lwtMsg, sizeof(lwtMsg),
             "{\"node_id\":\"%s\",\"status\":\"offline\",\"reason\":\"lwt\"}",
             NODE_ID);

    Serial.printf("[MQTT] Menghubungkan ke %s:%d sebagai %s...\n",
                  MQTT_BROKER, MQTT_PORT, clientId.c_str());

    // Daftarkan LWT pada paket CONNECT (willQoS=1, willRetain=true)
    if (mqtt.connect(clientId.c_str(), topicStatus.c_str(), 1, true, lwtMsg)) {
        char onlineMsg[128];
        snprintf(onlineMsg, sizeof(onlineMsg),
                 "{\"node_id\":\"%s\",\"status\":\"online\"}",
                 NODE_ID);
        mqtt.publish(topicStatus.c_str(), onlineMsg, true);  // Status ONLINE Retained
        mqtt.subscribe(topicCmdPump.c_str(), 1);             // Subscribe ulang saat reconnect
        Serial.printf("[MQTT] Terhubung! Status ONLINE (retained) & subscribe %s\n",
                      topicCmdPump.c_str());
        return true;
    }

    Serial.printf("[MQTT] Gagal konek (rc=%d), ulangi non-blocking 5 detik lagi.\n", mqtt.state());
    return false;
}

void publishDryAlertIfNeeded() {
    if (!pendingDryAlertPublish || !mqtt.connected()) {
        return;
    }
    char alertPayload[256];
    snprintf(alertPayload, sizeof(alertPayload),
             "{\"node_id\":\"%s\",\"alert\":\"DRY_SOIL\",\"soil_moisture_pct\":%.2f,"
             "\"threshold_pct\":%.1f,\"pump_action\":\"LOCAL_AUTO_ON\",\"uptime_ms\":%lu}",
             NODE_ID, latestSoilMoisturePct, SOIL_DRY_THRESHOLD_PCT, millis());

    // PubSubClient::publish(..., retained=false) -> bendera retain=false sesuai ketentuan C6
    bool ok = mqtt.publish(topicAlert.c_str(), alertPayload, false);
    if (ok) {
        pendingDryAlertPublish = false;
        Serial.printf("[C6-ALERT] Terkirim ke %s (retain=false): %s\n",
                      topicAlert.c_str(), alertPayload);
    } else {
        Serial.println("[C6-ALERT] Gagal publish alert ke broker, akan dicoba ulang.");
    }
}

void evaluateLocalDrySoilSafetyC6() {
    // Logika ini berjalan lokal di loop() dan TIDAK bergantung pada koneksi MQTT!
    if (latestSoilMoisturePct < SOIL_DRY_THRESHOLD_PCT) {
        if (!dryAlertLatched) {
            dryAlertLatched = true;
            pendingDryAlertPublish = true;
            Serial.printf("[C6-LOCAL] TANAH KERING TERDETEKSI (%.2f%% < %.1f%%) -> Menyalakan pompa lokal!\n",
                          latestSoilMoisturePct, SOIL_DRY_THRESHOLD_PCT);
        }
        applyPumpOutput(true);
    } else if (dryAlertLatched && latestSoilMoisturePct >= SOIL_RECOVERY_THRESHOLD_PCT) {
        dryAlertLatched = false;
        pendingDryAlertPublish = false;
        Serial.printf("[C6-LOCAL] Kelembapan tanah pulih (%.2f%% >= %.1f%%). Mengikuti perintah remote (%s).\n",
                      latestSoilMoisturePct, SOIL_RECOVERY_THRESHOLD_PCT, remotePumpCmd ? "ON" : "OFF");
        applyPumpOutput(remotePumpCmd);
    } else if (!dryAlertLatched) {
        applyPumpOutput(remotePumpCmd);
    }
}

void publishTelemetry() {
    if (!mqtt.connected()) {
        return;
    }
    telemetrySeq++;
    char payload[256];
    snprintf(payload, sizeof(payload),
             "{\"node_id\":\"%s\",\"seq\":%lu,\"temperature_c\":%.2f,"
             "\"humidity_pct\":%.2f,\"soil_moisture_pct\":%.2f,"
             "\"pump_state\":\"%s\",\"dry_alert\":%s}",
             NODE_ID, telemetrySeq, latestTempC, latestHumidityPct,
             latestSoilMoisturePct, pumpActive ? "ON" : "OFF",
             dryAlertLatched ? "true" : "false");

    bool ok = mqtt.publish(topicTelemetry.c_str(), payload, false);
    Serial.printf("[PUB-TEL] %s | ok=%d | %s\n",
                  topicTelemetry.c_str(), ok ? 1 : 0, payload);
}

void setup() {
    Serial.begin(115200);
    pinMode(PIN_PUMP_LED, OUTPUT);
    digitalWrite(PIN_PUMP_LED, LOW);
    pinMode(PIN_SOIL_POT, INPUT);

    dht.begin();
    buildTopics();

    mqtt.setServer(MQTT_BROKER, MQTT_PORT);
    mqtt.setCallback(mqttCallback);
    mqtt.setBufferSize(MQTT_BUFFER_SIZE);
    mqtt.setKeepAlive(MQTT_KEEPALIVE_SEC);

    Serial.println("====================================================");
    Serial.println("ESP32 Smart Irrigation Node - Lab-4 Minggu 6 (C6)");
    Serial.printf("Broker : %s:%d\n", MQTT_BROKER, MQTT_PORT);
    Serial.printf("Topik  : unib/%s/%s/%s/...\n", GROUP_ID, PROJECT_ID, NODE_ID);
    Serial.println("====================================================");

    ensureWifiConnectedNonBlocking();
}

void loop() {
    unsigned long now = millis();

    // 1. Pembacaan sensor lokal & fail-safe C6 berjalan independen dari jaringan
    if (now - lastSensorSampleMs >= 500UL || lastSensorSampleMs == 0) {
        lastSensorSampleMs = now;
        float t = dht.readTemperature();
        float h = dht.readHumidity();
        if (!isnan(t)) latestTempC = t;
        if (!isnan(h)) latestHumidityPct = h;
        latestSoilMoisturePct = readSoilMoisturePct();

        evaluateLocalDrySoilSafetyC6();
    }

    // 2. Koneksi Wi-Fi & MQTT non-blocking
    ensureWifiConnectedNonBlocking();
    if (WiFi.status() == WL_CONNECTED) {
        if (!mqtt.connected()) {
            reconnectMqttNonBlocking();
        } else {
            mqtt.loop();
            publishDryAlertIfNeeded();

            if (now - lastTelemetryMs >= TELEMETRY_INTERVAL_MS) {
                lastTelemetryMs = now;
                publishTelemetry();
            }
        }
    }
}
