# Praktikum IoT Minggu ke-6 (Lab-4)
## Broker Mosquitto 2.0, MQTT Pub/Sub, QoS 0/1/2, Retained Message, Persistent Session, LWT & ESP32 Wokwi

Implementasi proyek praktikum Lab-4 berdasarkan panduan [Praktikum_Minggu_06_MQTT_Broker_QoS_LWT.pdf](file:///c:/IoT/Minggu%206/Praktikum_Minggu_06_MQTT_Broker_QoS_LWT.pdf).

---

## 1. Struktur Proyek

```text
Minggu 6/
├── config/
│   └── mqtt_config.json              # Konfigurasi terpusat GROUP_ID, PROJECT_ID, broker, threshold C6
├── docs/
│   ├── desain-topik-mqtt.md          # Dokumentasi desain topik MQTT & arsitektur jaringan
│   └── laporan-lab04-minggu-06.md    # Tabel 3.1–3.2, jawaban C1–C6, ceklis verifikasi 3.3
├── esp32_wokwi/
│   ├── include/mqtt_config.h         # Konfigurasi pin, Wi-Fi, broker, GROUP_ID, threshold C6
│   ├── src/main.cpp                  # Firmware ESP32 (DHT22, Potensiometer, LED, LWT, & C6)
│   ├── diagram.json                  # Skematik Wokwi (ESP32 DevKit v1 + DHT22 + Pot + LED)
│   ├── platformio.ini                # Konfigurasi build PlatformIO + PubSubClient + DHT
│   └── wokwi.toml                    # Konfigurasi firmware & ELF untuk Wokwi VS Code
├── mosquitto/
│   ├── config/mosquitto.conf         # Listener 1883/9001 (0.0.0.0), persistence, logging detail
│   ├── data/                         # Direktori persistence broker Mosquitto
│   └── log/                          # Direktori log Mosquitto
├── python_tools/
│   ├── mqtt_common.py                # Helper topik & client Paho MQTT v2.1+
│   ├── mqtt_monitor_sub.py           # Subscriber wildcard (+/#), Retained flag, Persistent Session
│   ├── mqtt_device_sim.py            # Simulator node QoS 0/1/2, LWT, --crash-after, --clear-retained
│   └── requirements.txt              # paho-mqtt>=2.1.0
├── tests/
│   └── test_mqtt_tools.py            # Automated unit & protocol tests (unittest + mock broker)
├── docker-compose.yml                # Layanan eclipse-mosquitto:2.0 (port 1883 & 9001)
├── .gitignore
└── README.md
```

---

## 2. Kebutuhan Perangkat Lunak

- **Docker & Docker Compose** (untuk menjalankan `eclipse-mosquitto:2.0`)
- **Python 3.10+** dengan `paho-mqtt>=2.1.0`
- **MQTT Explorer** (visualisasi pohon topik dan pengujian manual publish/subscribe)
- **VS Code + PlatformIO + Ekstensi Wokwi Simulator** (untuk kompilasi dan menjalankan `esp32_wokwi`)
- **Git** (untuk version control dan push ke repositori kelompok)

---

## 3. Konfigurasi Awal (`GROUP_ID`)

Sebelum menjalankan simulasi (terutama saat memakai broker publik dari Wokwi), ubah `group_id` / `GROUP_ID` pada dua berkas berikut agar konsisten:
1. [config/mqtt_config.json](file:///c:/IoT/Minggu%206/config/mqtt_config.json) -> `"group_id": "<id-kelompok-anda>"`
2. [esp32_wokwi/include/mqtt_config.h](file:///c:/IoT/Minggu%206/esp32_wokwi/include/mqtt_config.h) -> `#define GROUP_ID "<id-kelompok-anda>"`

*(Setelah mengubah `mqtt_config.h`, build ulang firmware ESP32 dengan PlatformIO sebelum menjalankan Wokwi.)*

---

## 4. Instalasi & Menjalankan Komponen

### A. Broker Mosquitto Docker (Terminal 1)
```bash
docker compose up
```
Broker akan aktif pada `127.0.0.1:1883` (MQTT TCP) dan `127.0.0.1:9001` (WebSocket) dengan log paket kontrol tampil di terminal.

### B. Environment Python
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r python_tools\requirements.txt
```

### C. Pengujian Otomatis Python
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### D. Kompilasi & Simulasi ESP32 Wokwi
Build firmware via PlatformIO:
```powershell
pio run -d esp32_wokwi
```
Kemudian buka folder `esp32_wokwi` atau berkas [esp32_wokwi/diagram.json](file:///c:/IoT/Minggu%206/esp32_wokwi/diagram.json) di VS Code dan jalankan **Wokwi: Start Simulator**.

---

## 5. Panduan Demonstrasi 4 Ceklis Asisten Laboratorium

### Ceklis 1 — Mosquitto Docker & Wildcard (`+` dan `#`)
1. Pastikan `docker compose up` berjalan di Terminal 1.
2. Terminal 2 — uji wildcard multi-level `#`:
   ```bash
   python python_tools/mqtt_monitor_sub.py --topic "unib/<GROUP_ID>/lab04-irigasi/#" --qos 2
   ```
3. Terminal 3 — uji wildcard single-level `+`:
   ```bash
   python python_tools/mqtt_monitor_sub.py --topic "unib/<GROUP_ID>/lab04-irigasi/+/telemetry" --qos 2
   ```
4. Hubungkan **MQTT Explorer** ke `127.0.0.1:1883` dan subscribe ke `unib/<GROUP_ID>/#`.

### Ceklis 2 — QoS 0/1/2 & Persistent Session
1. Jalankan simulator secara bergantian dan amati log Mosquitto (atau Wireshark filter `mqtt`):
   - QoS 0: `python python_tools/mqtt_device_sim.py --qos 0 --count 3`
   - QoS 1: `python python_tools/mqtt_device_sim.py --qos 1 --count 3`
   - QoS 2: `python python_tools/mqtt_device_sim.py --qos 2 --count 3`
2. Uji **Persistent Session**:
   - Jalankan `python python_tools/mqtt_monitor_sub.py --persistent --client-id tim01-sub --qos 1`
   - Hentikan dengan `Ctrl+C`.
   - Kirim 4 pesan QoS 1: `python python_tools/mqtt_device_sim.py --qos 1 --count 4`
   - Jalankan ulang subscriber dengan `--persistent --client-id tim01-sub --qos 1` -> amati `SessionPresent=True` dan 4 pesan tertunda langsung diterima.
   - Ulangi langkah yang sama dengan `--qos 0 --count 4` -> amati 0 pesan tertunda diterima.

### Ceklis 3 — Crash LWT & Retained Message
1. Jalankan `mqtt_monitor_sub.py` untuk memantau topik status/proyek.
2. Jalankan mode crash:
   ```bash
   python python_tools/mqtt_device_sim.py --qos 1 --keepalive 10 --crash-after 15
   ```
3. Catat `t_crash` saat proses keluar paksa dan `t_LWT` saat pesan `offline` LWT muncul di subscriber, lalu hitung $\Delta t = t_{\text{LWT}} - t_{\text{crash}}$.
4. Tutup lalu jalankan ulang `mqtt_monitor_sub.py` -> buktikan status `offline` tetap diterima dengan penanda `[RETAINED]`.
5. Bandingkan dengan penghentian sopan `Ctrl+C` (tanpa `--crash-after`) -> amati pada log Mosquitto bahwa LWT tidak diterbitkan.

### Ceklis 4 — ESP32 Wokwi, MQTT Explorer, & Modifikasi C6
1. Jalankan simulator Wokwi pada `esp32_wokwi` (terhubung ke `broker.hivemq.com:1883`).
2. Hubungkan **MQTT Explorer** ke `broker.hivemq.com:1883` dan subscribe ke `unib/<GROUP_ID>/lab04-irigasi/#`.
3. Kirim payload `"ON"` lalu `"OFF"` ke topik `unib/<GROUP_ID>/lab04-irigasi/esp32-01/cmd/pump` dan amati LED hijau (GPIO 26) menyala/mati.
4. Turunkan potensiometer lengas tanah (GPIO 34) hingga `soil_moisture_pct < 30.0`:
   - LED pompa menyala otomatis secara lokal (terjadi juga meski koneksi Wi-Fi/MQTT diputus).
   - Pesan JSON darurat terbit satu kali ke `.../alert` dengan `retain=false`.
   - Naikkan kembali ke $\ge 35\%$ agar sistem siap mendeteksi kejadian kering berikutnya.
