# Laporan Praktikum Lab-3 (Minggu Ke-5): HTTP/REST, WebSocket Full-Duplex & Inspeksi Paket

**Mata Kuliah:** Teknologi Internet of Things (IoT) â€” Prodi S1 Informatika FT UNIB  
**Modul:** Lab-3 (Bobot 2% NA)  
**Sumber Bukti Tangkap Paket:** [lab03_http_ws.pcap](../lab_minggu_05_http_websocket/captures/lab03_http_ws.pcap) dan [lab03_metrics.json](../lab_minggu_05_http_websocket/captures/lab03_metrics.json)  

---

## 3.1 Tabel Pengamatan Eksperimen Laboratorium

### Tabel 3.1 â€” Pengukuran Paket: HTTP POST (Ganjil `seq=3`) vs WebSocket Frame (Genap `seq=4`)

Pengukuran diambil langsung pada aliran TCP *wire-level* melalui proxy loopback (`verify_and_capture.py`) dan diekspor ke `captures/lab03_http_ws.pcap` (enkapsulasi Ethernet 14 B + IPv4 20 B + TCP 20 B = 54 B; pada antarmuka Npcap Loopback 4 B header, selisihnya âˆ’10 B).

| Metrik Pengamatan | HTTP POST (`seq=3`) | WebSocket Frame (`seq=4`) | Sumber Bukti |
| --- | --- | --- | --- |
| Ukuran Payload JSON Aplikasi (B) | **110 B** | **110 B** | Payload JSON ter-serialize (`separators=(",",":")`) |
| Ukuran Total Frame di Wireshark (B) | **381 B** *(Ethernet/IP/TCP)* / **371 B** *(Npcap Loopback)* | **170 B** *(Ethernet/IP/TCP)* / **160 B** *(Npcap Loopback)* | Kolom *Length* / total byte frame (`54 + aplikasi`) |
| Overhead Protokol Aplikasi (B) | **217 B** *(header HTTP teks)* | **6 B** *(2 B header dasar + 4 B Masking-Key RFC 6455)* | Header HTTP vs header frame WebSocket |
| Status Bit Masked (Clientâ†’Srv) | Tidak Berlaku | **True** (`MASK = 1` pada Clientâ†’Server; `False` / `MASK = 0` pada Serverâ†’Client) | Seksi WebSocket (RFC 6455) |

Detail payload yang dibandingkan (`110 B` masing-masing):
- `seq=3` (HTTP POST): `{"node_id":"esp32-bengkulu-01","seq":3,"temp_c":30.15,"hum_pct":71.4,"water_level_cm":92.3,"pump_state":"OFF"}`
- `seq=4` (WS Text Frame): `{"node_id":"esp32-bengkulu-01","seq":4,"temp_c":30.25,"hum_pct":71.8,"water_level_cm":93.1,"pump_state":"OFF"}`

---

### Tabel 3.2 â€” Uji Kode Status HTTP & Latensi Push Kendali Aktuator

| Skenario Pengujian | Status / Latensi | Respons Server / Log Klien |
| --- | --- | --- |
| `POST /api/v1/telemetry` (Data Valid) | **HTTP 201 Created** | `{"status":"accepted","desired_pump_state":"OFF","alert":false,"seq":1}` |
| `POST /api/v1/telemetry` (`temp_c = -99`) | **HTTP 422 Unprocessable Entity** | `{"detail":[{"type":"greater_than_equal","loc":["body","temp_c"],"msg":"Input should be greater than or equal to -40","input":-99.0,"ctx":{"ge":-40.0}}]}` |
| Klik **Nyalakan Pompa** via WS Push (`DASHBOARD` â†’ `ESP32` â†’ `ACK`) | **server_rtt_ms = 0.5 ms** / **e2e_latency_ms = 0.7 ms** *(total terukur 0.86 ms)* | Server: `[WS-PUSH] node=esp32-bengkulu-01 pump=ON source=DASHBOARD delivered=True` Â· Klien menerima `ACTUATOR_CMD` (`pump_state="ON"`) dan membalas `ACK` secara instan |

---

## 3.2 Pertanyaan Analisis Laporan Praktikum Lab-3 (Level C1 â€“ C6)

### 1. [C1 â€“ Mengingat] Kode Status HTTP 101, 201, 422, dan 503 (IETF RFC 9110) & Aksi Firmware ESP32

1. **101 Switching Protocols**:
   - **Arti (RFC 9110):** Server menyetujui permintaan klien untuk beralih protokol aplikasi pada koneksi TCP yang sama (melalui header `Upgrade: websocket` dan `Connection: Upgrade`).
   - **Aksi pada Firmware ESP32:** `WebSocketsClient` menganggap koneksi full-duplex aktif (`WStype_CONNECTED`), mempertahankan soket TCP tetap terbuka, menjalankan `webSocket.loop()` tanpa `delay()` panjang, dan mengaktifkan `enableHeartbeat(15000, 3000, 2)` agar NAT tidak memutus koneksi.
2. **201 Created**:
   - **Arti (RFC 9110):** Permintaan (`POST`) berhasil diproses dan menghasilkan satu atau lebih *resource* baru pada server.
   - **Aksi pada Firmware ESP32:** Menganggap pengiriman telemetri sukses, membaca badan respons JSON (misalnya `desired_pump_state`), menaikkan `seqCounter`, dan memanggil `http.end()` untuk membebaskan soket TCP.
3. **422 Unprocessable Content / Unprocessable Entity**:
   - **Arti (RFC 9110 / WebDAV & FastAPI Pydantic):** Server memahami *Content-Type* (`application/json`) dan sintaks JSON-nya valid, tetapi isi/semantik data gagal melewati validasi skema (misalnya `temp_c: -99.0` melanggar batas `ge=-40.0`).
   - **Aksi pada Firmware ESP32:** **Jangan** melakukan *retry* membabi-buta dengan payload yang sama karena akan selalu ditolak. Catat log galat sensor, tandai pembacaan sebagai anomali/kalibrasi ulang sensor, lalu tutup koneksi dengan `http.end()`.
4. **503 Service Unavailable**:
   - **Arti (RFC 9110):** Server saat ini tidak siap menangani permintaan karena kelebihan beban atau pemeliharaan sementara (sering disertai header `Retry-After`).
   - **Aksi pada Firmware ESP32:** Tutup soket dengan `http.end()` (pastikan `http.setTimeout(3000)` aktif), simpan telemetri sementara ke buffer/antrean lokal jika perlu, lalu lakukan *exponential backoff* non-blocking berbasis `millis()` sebelum mencoba kirim ulang.

---

### 2. [C2 â€“ Memahami] Handshake `HTTP/1.1 101 Switching Protocols`, `Sec-WebSocket-Accept`, & Bit `Mask`

**Hasil Tangkap Handshake Nyata (`captures/lab03_metrics.json` & `captures/lab03_http_ws.pcap`):**

Request Klien (`GET /ws/device/esp32-bengkulu-01`):
```http
GET /ws/device/esp32-bengkulu-01 HTTP/1.1
Host: 127.0.0.1:18080
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Key: IwkasUHEicwc8588twuj5Q==
Sec-WebSocket-Version: 13
User-Agent: Python/3.14 websockets/17.1
```

Respons Server (`HTTP/1.1 101 Switching Protocols`):
```http
HTTP/1.1 101 Switching Protocols
Upgrade: websocket
Connection: Upgrade
Sec-WebSocket-Accept: axnmR7tFsa/VDN2xFS9wzTu3HSY=
date: Thu, 03 Dec 2026 08:22:26 GMT
server: uvicorn
```

**Mekanisme Pembuatan `Sec-WebSocket-Accept` (RFC 6455):**
1. Klien mengirim 16 byte acak yang di-encode Base64 pada header `Sec-WebSocket-Key` (pada tangkapan di atas: `IwkasUHEicwc8588twuj5Q==`).
2. Server menggabungkan string tersebut dengan GUID standar RFC 6455 `258EAFA5-E914-47DA-95CA-C5AB0DC85B11`:
   $$\text{concat} = \text{IwkasUHEicwc8588twuj5Q==} + \text{258EAFA5-E914-47DA-95CA-C5AB0DC85B11}$$
3. Server menghitung hash **SHA-1** (20 byte biner) dari string gabungan tersebut, lalu melakukan encoding **Base64**:
   $$\text{Base64}(\text{SHA-1}(\text{concat})) = \texttt{axnmR7tFsa/VDN2xFS9wzTu3HSY=}$$
4. Nilai ini cocok persis dengan header `Sec-WebSocket-Accept` yang dikirim Uvicorn, membuktikan bahwa server memahami protokol WebSocket dan tidak mengembalikan respons HTTP cache lama.

**Mengapa Bit `Mask` Bernilai `True` (Client â†’ Server) Namun `False` (Server â†’ Client):**
- Menurut **RFC 6455 Bagian 5.3**, seluruh frame dari **Klien â†’ Server wajib di-mask** (`Mask = 1` + 4 byte `Masking-Key` acak untuk XOR payload). Tujuannya adalah **mencegah serangan *cache poisoning* pada proxy perantara** yang mungkin salah mengira payload WebSocket dari klien sebagai permintaan HTTP valid berikutnya (karena muatan sudah teracak dengan kunci 32-bit acak per frame).
- Sebaliknya, frame dari **Server â†’ Klien tidak di-mask** (`Mask = 0`, tidak ada 4 byte `Masking-Key`) karena server tepercaya tidak menjadi vektor *proxy cache poisoning* dari klien, sehingga menghemat 4 byte header per frame pada arah server ke perangkat. (Terbukti pada tangkapan kami: frame `seq=4` Clientâ†’Server memiliki `masked: true`, header `6 B`; sedangkan frame `ACTUATOR_CMD` Serverâ†’Client memiliki `masked: false`, header `4 B`).

---

### 3. [C3 â€“ Menerapkan] Rasio Efisiensi Muatan ($\eta$) & Penghematan Bandwidth

Berdasarkan angka nyata pada **Tabel 3.1** (ukuran payload JSON identik $\text{Payload} = 110\text{ B}$):

1. **Menggunakan Total Frame Ethernet + IPv4 + TCP (`54 B` header transport/link):**
   - **Rasio efisiensi HTTP POST:**
     $$\eta_{\text{HTTP}} = \frac{110}{381} \approx 0.2887 \quad (28.87\%)$$
   - **Rasio efisiensi WebSocket Frame:**
     $$\eta_{\text{WS}} = \frac{110}{170} \approx 0.6471 \quad (64.71\%)$$
   - **Persentase penghematan bandwidth (Total Frame):**
     $$\text{Penghematan} = \frac{381 - 170}{381} \times 100\% = \frac{211}{381} \times 100\% \approx \mathbf{55.38\%}$$

2. *(Sebagai perbandingan pada antarmuka Npcap Loopback `44 B` transport/link: $\eta_{\text{HTTP}} = 110/371 = 29.65\%$, $\eta_{\text{WS}} = 110/160 = 68.75\%$, penghematan $56.87\%$; serta pada lapisan aplikasi murni: $327\text{ B}$ vs $116\text{ B}$, penghematan $64.53\%$).*

WebSocket lebih dari **2,2Ã— lebih efisien** dibanding HTTP POST untuk ukuran payload telemetri IoT yang sama karena tidak mengirim ulang header teks HTTP (`217 B`) pada setiap pengiriman data.

---

### 4. [C4 â€“ Menganalisis] Penelusuran Alur Pesan Kendali Pompa & Perbandingan vs *HTTP Short Polling*

**Alur Perjalanan Pesan Kendali Pompa (End-to-End di [backend/main.py](../lab_minggu_05_http_websocket/backend/main.py)):**
1. **Browser Dashboard ([index.html](../lab_minggu_05_http_websocket/backend/static/index.html)):** Pengguna menekan tombol **Nyalakan Pompa** â†’ fungsi JS `sendPumpCmd('ON')` mengirim JSON `{"type":"PUMP_CMD","node_id":"esp32-bengkulu-01","pump_state":"ON","client_ts_ms":...}` melalui koneksi WebSocket persisten **`/ws/dashboard`**.
2. **Endpoint Dashboard (`websocket_dashboard` di `backend/main.py`):** Menerima JSON lewat `await websocket.receive_json()`, memvalidasi tipe `PUMP_CMD`, lalu memanggil fungsi asinkron **`await push_command_to_device(node_id, pump_state, source="DASHBOARD", client_ts_ms=...)`**.
3. **Router Perintah (`push_command_to_device` di `backend/main.py`):** Memperbarui `device_state[node_id] = pump_state`, mencari soket perangkat di `device_sockets.get(node_id)` (yang terdaftar pada endpoint **`/ws/device/{node_id}`**), mengirim JSON `ACTUATOR_CMD` secara langsung melalui `await ws.send_json(cmd_payload)`, mencetak `[WS-PUSH]`, dan memanggil `await broadcast_dashboards({"type": "CMD_DISPATCHED", ...})`.
4. **Klien ESP32 / Simulator (`onWebSocketEvent` di `esp32_wokwi/src/main.cpp` & `receive_commands` di `simulated_esp32_client.py`):** Menerima frame teks `ACTUATOR_CMD`, langsung memanggil `applyPumpState(true)` (GPIO 26 HIGH), lalu mengirim balik frame **`ACK`** ke **`/ws/device/{node_id}`**.
5. **Konfirmasi ke Dashboard (`websocket_device` â†’ `broadcast_dashboards`):** Server menerima `ACK`, menghitung `server_rtt_ms` & `e2e_latency_ms`, lalu menyiarkan event `ACK` ke seluruh klien **`/ws/dashboard`**.

**Mengapa Jauh Lebih Cepat Dibandingkan *HTTP Short Polling* Setiap 5 Detik:**
- Pada *HTTP short polling* setiap 5 detik, jika operator menekan tombol tepat setelah siklus poll sebelumnya, perangkat harus menunggu hingga **5.000 ms** (rata-rata **2.500 ms**), ditambah overhead handshake TCP + header HTTP di setiap siklus walaupun tidak ada perubahan perintah.
- Pada WebSocket full-duplex, soket TCP sudah terbuka penuh dan server melakukan **event-driven push** seketika perintah diterima, menghasilkan latensi ujung-ke-ujung terukur sebesar **0,70 ms** (*server RTT* **0,50 ms**) â€” lebih cepat lebih dari **3.500Ã—** dibanding rata-rata polling 5 detik dan bebas lalu lintas polling kosong.

---

### 5. [C5 â€“ Mengevaluasi] Evaluasi WebSocket vs HTTP/REST & Dua Contoh Fitur Proyek PjBL

**Evaluasi:** WebSocket **tidak** selalu lebih baik daripada HTTP/REST untuk seluruh komponen sistem IoT. WebSocket unggul pada komunikasi *real-time*, frekuensi tinggi, dan push dua arah berlatensi rendah, namun memaksa server menyimpan *state* koneksi TCP per perangkat (*stateful*), lebih sulit di-*cache* oleh CDN/HTTP proxy, dan kurang cocok untuk transfer berkas besar atau operasi CRUD berbasis sumber daya standar.

**Dua Contoh Fitur Proyek PjBL yang Lebih Tepat Menggunakan HTTP/REST:**
1. **Pengunduhan Pembaruan Firmware OTA (*Over-The-Air*) & Konfigurasi Awal Perangkat (`GET /api/v1/firmware/latest.bin` / `GET /api/v1/config/{node_id}`):**
   - **Alasan:** Transfer biner berukuran besar membutuhkan mekanisme *Content-Length*, *Range requests* (lanjut unduh jika terputus), verifikasi checksum/ETag, serta dukungan *caching* HTTP/CDN. HTTP/REST bersifat *stateless* dan tidak perlu menjaga soket WebSocket tetap terbuka hanya untuk mengambil konfigurasi berkala.
2. **Autentikasi, Manajemen Pengguna/Perangkat, dan Pengambilan Data Agregasi/Riwayat Laporan (`POST /api/v1/auth/login`, `GET /api/v1/stats`, ekspor CSV/JSON):**
   - **Alasan:** Operasi *request-response* sesekali yang membutuhkan semantik kode status HTTP standar (`200`, `201`, `401`, `403`, `422`), validasi skema OpenAPI/Swagger, *rate limiting* API gateway, serta integrasi mudah dengan aplikasi web/mobile maupun layanan pihak ketiga tanpa memelihara soket persisten.

---

### 6. [C6 â€“ Mencipta] Implementasi `GET /api/v1/stats` & `AUTO_FLOOD_GUARD`

**Kode Modifikasi pada [backend/main.py](../lab_minggu_05_http_websocket/backend/main.py):**

1. **Auto-Mitigasi Banjir (`process_telemetry_record`):**
```python
async def process_telemetry_record(
    payload: TelemetryPayload,
    transport: Literal["HTTP_POST", "WS_FRAME"],
) -> dict[str, Any]:
    record = payload.model_dump()
    record["transport"] = transport
    record["alert"] = payload.water_level_cm >= FLOOD_THRESHOLD_CM
    record["received_at"] = utc_now_iso()

    telemetry_history.append(record)
    await broadcast_dashboards({"type": "TELEMETRY", "data": record})

    if record["alert"]:
        await push_command_to_device(
            payload.node_id,
            "ON",
            source="AUTO_FLOOD_GUARD",
        )

    return record
```

2. **Endpoint Statistik 50 Rekaman Terakhir (`GET /api/v1/stats`):**
```python
@app.get("/api/v1/stats")
async def get_water_level_stats() -> dict[str, Any]:
    recent = list(telemetry_history)[-STATS_WINDOW:]
    if not recent:
        return {
            "window_size": STATS_WINDOW,
            "sample_count": 0,
            "avg_water_level_cm": None,
            "min_water_level_cm": None,
            "max_water_level_cm": None,
        }

    levels = [float(item["water_level_cm"]) for item in recent]
    return {
        "window_size": STATS_WINDOW,
        "sample_count": len(levels),
        "avg_water_level_cm": round(sum(levels) / len(levels), 2),
        "min_water_level_cm": round(min(levels), 2),
        "max_water_level_cm": round(max(levels), 2),
    }
```

**Bukti Eksekusi Nyata (dari `verify_and_capture.py` & `simulated_esp32_client.py`):**
- Saat telemetri banjir `water_level_cm = 165.4` dikirim (`seq=5`), server merespons HTTP `201`:
  `{"status": "accepted", "desired_pump_state": "ON", "alert": true, "seq": 5}`
- Secara otomatis server memanggil `push_command_to_device("esp32-bengkulu-01", "ON", source="AUTO_FLOOD_GUARD")` dan mengirim frame WebSocket ke perangkat:
  `{"type": "ACTUATOR_CMD", "node_id": "esp32-bengkulu-01", "pump_state": "ON", "source": "AUTO_FLOOD_GUARD", ...}`
- Respons `GET /api/v1/stats` setelah 4 sampel (`88.5`, `92.3`, `93.1`, `165.4`):
  `{"window_size": 50, "sample_count": 4, "avg_water_level_cm": 109.83, "min_water_level_cm": 88.5, "max_water_level_cm": 165.4}`
- Pengujian jendela geser 50 rekaman pada `pytest` (`test_c6_stats_last_50_window` dengan 60 rekaman) menghasilkan `sample_count = 50`, `min = 50.0`, `max = 99.0`, `avg = 74.5` (**PASSED**).

---

## 3.3 Ceklis Verifikasi Laboratorium (Status Eksekusi)

| No | Unjuk Kerja yang Diverifikasi Asisten Laboratorium | Status Verifikasi Lokal | Catatan Bukti |
| --- | --- | --- | --- |
| 1 | Server FastAPI berjalan stabil; uji Swagger UI mengembalikan kode 201 (valid) dan 422 (invalid Pydantic). | **Lulus (Teruji)** | `pytest` (`4 passed in 0.55s`) & `verify_and_capture.py` (`201` dan `422`). |
| 2 | Tangkapan paket Wireshark memperlihatkan HTTP 101, HTTP POST, dan WebSocket Text Frame lengkap dengan data Tabel 3.1. | **Data Terukur & PCAP Siap** | Tersimpan di `captures/lab03_http_ws.pcap` dan `captures/lab03_metrics.json`. Buka berkas `.pcap` di Wireshark saat demo ke asisten. |
| 3 | Kendali tombol pompa di Dashboard Web langsung memicu `[WS-PUSH]` + `ACK` secara instan tanpa polling ulang. | **Lulus (Teruji)** | Terukur `server_rtt_ms = 0.5 ms`, `e2e_latency_ms = 0.7 ms` + simulasi penuh pada `simulated_esp32_client.py`. |
| 4 | Fitur tambahan C6 (`GET /api/v1/stats` & Auto-Flood Guard) berfungsi dan telah di-push ke cabang Git kelompok. | **Fungsi Lulus Â· Git Menunggu Push** | Implementasi & uji fungsi lulus; lakukan `git add / commit / push` ke repositori Git kelompok Anda. |


