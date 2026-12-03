#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <WebSocketsClient.h>
#include <ArduinoJson.h>
#include <DHT.h>

// Konfigurasi Wi-Fi & Server Backend
const char* WIFI_SSID = "Wokwi-GUEST";
const char* WIFI_PASS = "";
const char* SERVER_HOST = "YOUR_TUNNEL_OR_LOCAL_IP";
const uint16_t SERVER_PORT = 8000;
const char* NODE_ID = "esp32-bengkulu-01";

// Pemetaan Pin Perangkat Keras (sesuai Panduan Lab-3)
#define DHT_PIN 4
#define DHT_TYPE DHT22
#define WATER_POT_PIN 34
#define PUMP_LED_PIN 26
#define OVERRIDE_BTN_PIN 15

DHT dht(DHT_PIN, DHT_TYPE);
WebSocketsClient webSocket;

unsigned long seqCounter = 1;
unsigned long lastTelemetryMs = 0;
const unsigned long TELEMETRY_INTERVAL_MS = 2000;

bool pumpOn = false;
int lastBtnReading = HIGH;
int stableBtnState = HIGH;
unsigned long lastDebounceMs = 0;
const unsigned long DEBOUNCE_DELAY_MS = 50;

void applyPumpState(bool on) {
  pumpOn = on;
  digitalWrite(PUMP_LED_PIN, pumpOn ? HIGH : LOW);
  Serial.printf("[ACTUATOR] Pompa %s\n", pumpOn ? "ON" : "OFF");
}

void onWebSocketEvent(WStype_t type, uint8_t* payload, size_t length) {
  if (type == WStype_CONNECTED) {
    Serial.println("[WS] Terhubung ke server backend");
  } else if (type == WStype_DISCONNECTED) {
    Serial.println("[WS] Terputus dari server backend");
  } else if (type == WStype_TEXT) {
    JsonDocument doc;
    if (!deserializeJson(doc, payload, length) &&
        strcmp(doc["type"] | "", "ACTUATOR_CMD") == 0) {
      bool targetOn = strcmp(doc["pump_state"] | "OFF", "ON") == 0;
      applyPumpState(targetOn);

      JsonDocument ack;
      ack["type"] = "ACK";
      ack["node_id"] = NODE_ID;
      ack["pump_state"] = pumpOn ? "ON" : "OFF";
      ack["source"] = doc["source"] | "SERVER";
      if (!doc["server_ts_ms"].isNull()) ack["server_ts_ms"] = doc["server_ts_ms"];
      if (!doc["client_ts_ms"].isNull()) ack["client_ts_ms"] = doc["client_ts_ms"];

      String ackStr;
      serializeJson(ack, ackStr);
      webSocket.sendTXT(ackStr);
    }
  }
}

void sendTelemetryHttp(float temp, float hum, float waterCm) {
  HTTPClient http;
  http.begin(String("http://") + SERVER_HOST + ":" + SERVER_PORT + "/api/v1/telemetry");
  http.addHeader("Content-Type", "application/json");
  http.setTimeout(3000);

  JsonDocument doc;
  doc["node_id"] = NODE_ID;
  doc["seq"] = seqCounter;
  doc["temp_c"] = temp;
  doc["hum_pct"] = hum;
  doc["water_level_cm"] = waterCm;
  doc["pump_state"] = pumpOn ? "ON" : "OFF";

  String body;
  serializeJson(doc, body);

  int code = http.POST(body);
  Serial.printf("[HTTP POST #%lu] Kode=%d Payload=%u B\n", seqCounter, code, body.length());
  http.end();
}

void sendTelemetryWs(float temp, float hum, float waterCm) {
  JsonDocument doc;
  doc["node_id"] = NODE_ID;
  doc["seq"] = seqCounter;
  doc["temp_c"] = temp;
  doc["hum_pct"] = hum;
  doc["water_level_cm"] = waterCm;
  doc["pump_state"] = pumpOn ? "ON" : "OFF";

  String body;
  serializeJson(doc, body);
  webSocket.sendTXT(body);
  Serial.printf("[WS FRAME #%lu] Payload=%u B\n", seqCounter, body.length());
}

void handleManualOverrideButton() {
  int reading = digitalRead(OVERRIDE_BTN_PIN);
  if (reading != lastBtnReading) {
    lastDebounceMs = millis();
  }
  if ((millis() - lastDebounceMs) > DEBOUNCE_DELAY_MS) {
    if (reading != stableBtnState) {
      stableBtnState = reading;
      if (stableBtnState == LOW) {
        applyPumpState(!pumpOn);
        JsonDocument ack;
        ack["type"] = "ACK";
        ack["node_id"] = NODE_ID;
        ack["pump_state"] = pumpOn ? "ON" : "OFF";
        ack["source"] = "MANUAL_OVERRIDE";
        String ackStr;
        serializeJson(ack, ackStr);
        webSocket.sendTXT(ackStr);
      }
    }
  }
  lastBtnReading = reading;
}

void setup() {
  Serial.begin(115200);
  pinMode(PUMP_LED_PIN, OUTPUT);
  pinMode(OVERRIDE_BTN_PIN, INPUT_PULLUP);
  applyPumpState(false);

  dht.begin();

  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Menghubungkan Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(250);
    Serial.print(".");
  }
  Serial.printf("\nWi-Fi terhubung, IP: %s\n", WiFi.localIP().toString().c_str());

  String wsPath = String("/ws/device/") + NODE_ID;
  webSocket.begin(SERVER_HOST, SERVER_PORT, wsPath.c_str());
  webSocket.onEvent(onWebSocketEvent);
  webSocket.setReconnectInterval(3000);
  webSocket.enableHeartbeat(15000, 3000, 2);
}

void loop() {
  webSocket.loop();
  handleManualOverrideButton();

  unsigned long now = millis();
  if (now - lastTelemetryMs >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryMs = now;

    float temp = dht.readTemperature();
    float hum = dht.readHumidity();
    if (isnan(temp)) temp = 29.5f;
    if (isnan(hum)) hum = 70.0f;

    int rawAdc = analogRead(WATER_POT_PIN);
    float waterCm = (rawAdc / 4095.0f) * 500.0f;

    if (seqCounter % 2 == 1) {
      sendTelemetryHttp(temp, hum, waterCm);
    } else {
      sendTelemetryWs(temp, hum, waterCm);
    }
    seqCounter++;
  }
}

