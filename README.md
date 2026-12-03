# Praktikum IoT Minggu Ke-4 — Edge Gateway, Serial Ingestion, Docker & Serialisasi Data

Implementasi lengkap **Praktikum Formatif (M4)** mata kuliah Teknologi Internet of Things (IoT), Program Studi S1 Informatika, Fakultas Teknik, Universitas Bengkulu.

---

## 1. Tujuan Praktikum

1. Membangun jembatan komunikasi serial UART (`115200 baud`, pembingkaian baris `\n`) antara mikrokontroler sensor (**ESP32** / simulator) dan **Edge Gateway** menggunakan pustaka Python `pyserial`.
2. Mengukur secara empiris efisiensi tiga format serialisasi data IoT (**JSON RFC 8259**, **CBOR RFC 8949**, dan **Protocol Buffers v3**) dari sisi ukuran *payload* dan waktu *encode* ($N = 10.000$ iterasi).
3. Mengorkestrasikan layanan multi-kontainer (**`gateway-bridge`** + **`local-broker` Mosquitto** + **`simulated-sender`**) menggunakan Docker & Docker Compose serta menguji ketahanan koneksi (*auto-reconnect*).
4. Mengimplementasikan pengarsipan lokal CBOR (`telemetry_archive.cbor`) serta mekanisme **Offline Store-and-Forward** berbasis SQLite (`pending_telemetry`).

---

## 2. Struktur Folder Proyek

```text
Minggu 4/
├── .gitignore
├── README.md
├── docs/
│   └── laporan-minggu-04.md             # Tabel 3.1–3.2, jawaban analisis C1–C6, ceklis 3.3
├── esp32_sender_wokwi/
│   ├── src/
│   │   └── main.cpp                     # Firmware pengirim serial ESP32 (Listing 1 modul)
│   ├── diagram.json                     # Skematik Wokwi (ESP32 DevKit + Potensiometer GPIO 34)
│   ├── platformio.ini                   # Konfigurasi PlatformIO + ArduinoJson
│   └── wokwi.toml                       # Konfigurasi simulator Wokwi VS Code
├── lab03_minggu_04_edge_gateway/
│   ├── config.py                        # Konfigurasi terpusat berbasis environment variable
│   ├── simulated_sender.py              # Simulator UART ESP32 (mode TCP loopback & Linux pty)
│   ├── telemetry.proto                  # Kontrak skema Protocol Buffers v3 (Listing 2 modul)
│   ├── telemetry_pb2.py                 # Hasil kompilasi telemetry.proto
│   ├── benchmark_serialization.py       # Benchmark JSON vs CBOR vs Protobuf (Listing 3 modul)
│   ├── cbor_archiver.py                 # Modul C3: arsip CBOR Sequence ke telemetry_archive.cbor
│   ├── store_and_forward.py             # Modul C6: antrean FIFO SQLite (tabel pending_telemetry)
│   ├── gateway_service.py               # Layanan utama Edge Gateway (serial -> CBOR/Protobuf -> MQTT)
│   ├── mosquitto/
│   │   ├── config/mosquitto.conf        # Konfigurasi broker Mosquitto 2.0 (port 1883)
│   │   ├── data/.gitkeep
│   │   └── log/.gitkeep
│   ├── requirements.txt                 # pyserial, cbor2, protobuf, paho-mqtt
│   ├── Dockerfile                       # Image kontainer gateway-bridge (non-root appuser)
│   └── docker-compose.yml               # Orkestrasi local-broker + simulated-sender + gateway-bridge
└── tests/
    └── test_edge_gateway.py             # Suite pengujian otomatis pytest
```

---

## 3. Prasyarat Perangkat Lunak

- **Python 3.10+** (diuji pada Python 3.12.10)
- **Docker Engine** & **Docker Compose v2**
- **Kompilator `protoc`** (atau `grpcio-tools` di Python untuk kompilasi `.proto`)
- *(Opsional Hardware/Wokwi)* PlatformIO / Wokwi untuk VS Code & ESP32 DevKitC

---

## 4. Instalasi & Kompilasi Skema

```bash
# 1. Buat virtual environment & pasang dependensi
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r lab03_minggu_04_edge_gateway/requirements.txt
pip install grpcio-tools pytest

# 2. Kompilasi telemetry.proto (opsional jika ingin generate ulang telemetry_pb2.py)
cd lab03_minggu_04_edge_gateway
python -m grpc_tools.protoc -I. --python_out=. telemetry.proto
# atau jika binary protoc terpasang secara sistem:
# protoc --python_out=. telemetry.proto
```

---

## 5. Cara Menjalankan Eksperimen

### Eksperimen 1 — Serial Ingestion (Tanpa Hardware via Simulator)

**Terminal 1 (Simulator Pengirim ESP32):**
```bash
cd lab03_minggu_04_edge_gateway
# Di Windows / Docker (TCP loopback socket://127.0.0.1:5000):
python simulated_sender.py --mode tcp --host 127.0.0.1 --port 5000

# Di Linux / macOS (pseudo-terminal /dev/pts/X):
# python3 simulated_sender.py --mode pty
```

**Terminal 2 (Edge Gateway):**
```bash
cd lab03_minggu_04_edge_gateway
# Arahkan ke port simulator TCP (atau /dev/pts/X di Linux, atau COM3 / /dev/ttyUSB0 untuk ESP32 fisik):
python gateway_service.py --port socket://127.0.0.1:5000
```

> **Catatan Linux Hardware Fisik:** Pastikan user tergabung di grup `dialout`:
> `sudo usermod -aG dialout $USER` lalu *logout/login* ulang sebelum menjalankan `gateway_service.py --port /dev/ttyUSB0`.

### Eksperimen 2 — Benchmark Serialisasi (JSON vs CBOR vs Protobuf)

```bash
cd lab03_minggu_04_edge_gateway
python benchmark_serialization.py
```

Hasil eksekusi aktual ($N = 10.000$ iterasi):
`JSON=143B (4.98us) | CBOR=110B (2.53us) | Proto=50B (0.85us)`

### Eksperimen 3 — Orkestrasi Docker Compose & Uji Ketahanan Putus Koneksi

```bash
cd lab03_minggu_04_edge_gateway
docker compose up -d --build
docker compose ps
docker compose logs -f gateway-bridge
```

*(Jika port `1883` host sedang dipakai layanan lain seperti praktikum lain, jalankan dengan `MQTT_HOST_PORT=11883 docker compose up -d --build`.)*

**Simulasi putus kabel USB / sumber serial selama 10 detik:**
```bash
docker compose stop simulated-sender
# Tunggu 10 detik dan amati log retry pada gateway-bridge
Start-Sleep -Seconds 10   # atau sleep 10 di Linux/macOS
docker compose start simulated-sender
docker compose logs --tail=30 gateway-bridge
```

---

## 6. Pengujian Otomatis (`pytest`)

Dari folder root proyek (`Minggu 4/`):

```bash
pytest -v tests/test_edge_gateway.py
```

Pengujian mencakup:
- Pembingkaian UART dan pembuangan potongan frame awal (`JSONDecodeError`).
- Round-trip skema `TelemetryPacket` Protobuf v3 dan validasi urutan ukuran benchmark (`Proto < CBOR < JSON`).
- Pengarsipan 20 rekaman CBOR ke `telemetry_archive.cbor` (C3).
- Antrean SQLite Offline Store-and-Forward FIFO dengan simulasi putus/pulih broker (C6).
- Integrasi `simulated_sender` TCP loopback dengan `EdgeGateway`.

---

## 7. Dokumentasi Lengkap

Seluruh tabel pengamatan (Tabel 3.1 & Tabel 3.2), perhitungan dan analisis **C1–C6**, serta ceklis verifikasi asisten tersedia di [docs/laporan-minggu-04.md](docs/laporan-minggu-04.md).
