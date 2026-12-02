# Desain Topik MQTT & Arsitektur Jaringan — Praktikum IoT Minggu 6 (Lab-4)

## 1. Konvensi Hierarki Topik

Seluruh komponen (Python tools, firmware ESP32 Wokwi, dan MQTT Explorer) menggunakan hierarki topik terstruktur:

```text
unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/<kategori>
```

Konfigurasi default terpusat berada pada:
- Python: [config/mqtt_config.json](file:///c:/IoT/Minggu%206/config/mqtt_config.json)
- ESP32: [esp32_wokwi/include/mqtt_config.h](file:///c:/IoT/Minggu%206/esp32_wokwi/include/mqtt_config.h)

Nilai bawaan sebelum praktikum:
- `GROUP_ID`: `ganti-group-id` *(wajib diganti identitas kelompok Anda sebelum uji broker publik)*
- `PROJECT_ID`: `lab04-irigasi`
- `NODE_ID`: `esp32-01` (perangkat ESP32) dan `sim-node-01` (simulator Python)

---

## 2. Matriks Spesifikasi Topik MQTT

| Nama Topik | Fungsi | Publisher | Subscriber | Format Payload | QoS | Retain |
| :--- | :--- | :--- | :--- | :--- | :---: | :---: |
| `unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/telemetry` | Mengirim data pembacaan sensor suhu, kelembapan udara, dan lengas tanah secara periodik | ESP32 / `mqtt_device_sim.py` | `mqtt_monitor_sub.py`, MQTT Explorer | JSON | `0` / `1` / `2` (Python); `0` (PubSubClient ESP32) | `false` |
| `unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/status` | Menyimpan status ketersediaan node (`online` saat konek, `offline` via LWT saat putus mendadak) | ESP32 / `mqtt_device_sim.py` (dan Broker saat LWT) | `mqtt_monitor_sub.py`, MQTT Explorer | JSON | `1` (LWT & status simulator) | `true` |
| `unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/cmd/pump` | Mengirim perintah kendali pompa irigasi/LED (GPIO 26) ke ESP32 | MQTT Explorer / CLI | ESP32 (`esp32_wokwi`) | String `"ON"` atau `"OFF"` | `1` (subscribe ESP32) | `false` |
| `unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/alert` | Peringatan darurat otomatis (C6) saat `soil_moisture_pct < 30.0` | ESP32 (`esp32_wokwi`) | `mqtt_monitor_sub.py`, MQTT Explorer | JSON | `0` (batas `PubSubClient` ESP32; atau `1` jika memakai `esp-mqtt`) | `false` |

### Topik Wildcard untuk Monitoring (Ceklis 1)
- **Single-level wildcard (`+`)**:
  `unib/<GROUP_ID>/<PROJECT_ID>/+/telemetry` -> Mencocokkan telemetri seluruh node (`esp32-01`, `sim-node-01`, dll.) di bawah proyek yang sama, tanpa mencocokkan subtopik bertingkat seperti `cmd/pump`.
- **Multi-level wildcard (`#`)**:
  `unib/<GROUP_ID>/<PROJECT_ID>/#` -> Mencocokkan seluruh topik di bawah proyek (`telemetry`, `status`, `cmd/pump`, `alert`) sekaligus.

---

## 3. Contoh Payload & Komunikasi

### A. Telemetri (`.../telemetry`)
```json
{
  "node_id": "esp32-01",
  "seq": 12,
  "temperature_c": 27.50,
  "humidity_pct": 68.00,
  "soil_moisture_pct": 42.35,
  "pump_state": "OFF",
  "dry_alert": false
}
```

### B. Status Online & LWT Offline (`.../status`, `retain=true`)
Saat perangkat terhubung:
```json
{"node_id":"esp32-01","status":"online"}
```
Saat perangkat putus mendadak (diterbitkan otomatis oleh broker melalui LWT):
```json
{"node_id":"esp32-01","status":"offline","reason":"lwt"}
```
*(Pada simulator Python `mqtt_device_sim.py`, field `reason` bernilai `"lwt_unexpected_disconnect"`.)*

### C. Perintah Kendali Pompa (`.../cmd/pump`)
- Mengaktifkan pompa/LED: `ON`
- Mematikan pompa/LED: `OFF`

### D. Peringatan Tanah Kering Otomatis C6 (`.../alert`, `retain=false`)
Dipicu satu kali saat `soil_moisture_pct` turun di bawah `30.0%` (dengan hysteresis pemulihan `>= 35.0%` agar tidak membanjiri broker):
```json
{
  "node_id": "esp32-01",
  "alert": "DRY_SOIL",
  "soil_moisture_pct": 24.18,
  "threshold_pct": 30.0,
  "pump_action": "LOCAL_AUTO_ON",
  "uptime_ms": 18420
}
```

---

## 4. Arsitektur Jaringan & Pemilihan Broker

| Skenario Pengujian | Lingkungan Klien | Broker Target | Alasan Teknis |
| :--- | :--- | :--- | :--- |
| **1. Eksperimen Broker Lokal (Ceklis 1–3)** | Docker Mosquitto + `mqtt_monitor_sub.py` + `mqtt_device_sim.py` + MQTT Explorer | `127.0.0.1:1883` (TCP) / `9001` (WS) | Seluruh komponen berjalan di komputer yang sama; port `1883` dan `9001` diikat ke `0.0.0.0` di dalam kontainer Docker. Broker tidak diekspos ke internet publik. |
| **2. Eksperimen ESP32 Wokwi (Ceklis 4)** | Simulator Wokwi (cloud/browser) + MQTT Explorer | `broker.hivemq.com:1883` (dengan `GROUP_ID` unik) | ESP32 pada Wokwi berjalan di jaringan virtual Wokwi (`Wokwi-GUEST`) dan **tidak dapat menjangkau `127.0.0.1` komputer lokal**. Karena itu digunakan broker publik dengan isolasi topik `unib/<GROUP_ID>/...`. |
| **3. Demonstrasi Integrasi Terpadu (Alternatif ESP32 Fisik)** | ESP32 fisik pada Wi-Fi LAN yang sama dengan PC Docker | `<IP_LAN_PC>:1883` | ESP32 fisik dapat langsung terhubung ke Mosquitto Docker lokal melalui IP LAN komputer tanpa mengekspos port 1883 ke internet. |
