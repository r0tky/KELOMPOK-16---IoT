# Lab-3: HTTP/REST (FastAPI), WebSocket Full-Duplex & Wireshark

Starter kit dan implementasi lengkap Praktikum Minggu Ke-5 Teknologi IoT (Prodi S1 Informatika FT UNIB).

## Struktur Direktori

- `backend/main.py` — Server asinkron FastAPI + Pydantic + WebSocket (`/api/v1/telemetry`, `/latest`, `/api/v1/stats`, `/ws/device/{node_id}`, `/ws/dashboard`) + `AUTO_FLOOD_GUARD`.
- `backend/static/index.html` — Dashboard Web real-time dengan tombol **Nyalakan Pompa** / **Matikan** dan pembacaan latensi `[WS-PUSH]` + `ACK`.
- `simulated_esp32_client.py` — Simulator klien Python (seq ganjil via HTTP POST, seq genap via WebSocket Text Frame, serta penerima `ACTUATOR_CMD` + balasan `ACK`).
- `esp32_wokwi/` — Firmware ESP32 (`src/main.cpp`), konfigurasi PlatformIO (`platformio.ini`), dan skema rangkaian Wokwi (`diagram.json`, `wokwi.toml`).
- `scripts/verify_and_capture.py` — Skrip verifikasi otomatis end-to-end + proxy tangkap paket TCP yang menghasilkan `captures/lab03_http_ws.pcap` dan `captures/lab03_metrics.json`.
- `tests/test_lab03.py` — Suite uji otomatis `pytest`.
- `docs/laporan-lab03-minggu-05.md` — Laporan lengkap Tabel 3.1–3.2, jawaban C1–C6, dan status ceklis 3.3.

## Menjalankan Server & Simulator Secara Lokal

1. Jalankan server FastAPI di direktori `backend/`:
   ```powershell
   uvicorn main:app --host 0.0.0.0 --port 8000 --reload
   ```
   Buka `http://127.0.0.1:8000/` (Dashboard) dan `http://127.0.0.1:8000/docs` (Swagger UI).

2. Jalankan simulator ESP32 di terminal kedua:
   ```powershell
   python simulated_esp32_client.py --duration 30
   ```
   (Opsional: tambahkan `--flood-seq 6` untuk menguji pemicu otomatis `AUTO_FLOOD_GUARD`).

3. Jalankan pengujian otomatis:
   ```powershell
   pytest tests/test_lab03.py -v
   ```

