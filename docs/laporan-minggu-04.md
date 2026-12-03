# Laporan Pengamatan & Analisis Praktikum IoT Minggu Ke-4
**Topik:** Edge Gateway, Serial Ingestion, Docker Compose, & Serialisasi Data (JSON vs CBOR vs Protocol Buffers v3)

---

## 1. Tabel Pengamatan Eksperimen Laboratorium (Bagian 3.1)

### Tabel 3.1 — Hasil Benchmark Kuantitatif Serialisasi Data IoT ($N = 10.000$ Iterasi)

Hasil pengukuran aktual eksekusi `python benchmark_serialization.py` pada lingkungan pengujian (`Python 3.12.10`):

| No | Format Serialisasi | Ukuran (Byte) | Encode ($\mu\text{s}$) | Reduksi vs JSON | Kebutuhan Skema Eksternal |
|---:|---|---:|---:|---:|---|
| 1 | JSON (RFC 8259) | 143 | 4.98 | 0,0% (Baseline) | Tidak (*Self-describing*) |
| 2 | CBOR (RFC 8949) | 110 | 2.53 | 23,08% | Tidak (*Self-describing*) |
| 3 | Protocol Buffers v3 | 50 | 0.85 | 65,03% | Ya (`.proto` dikompilasi) |

> **Catatan:** Data uji sesuai Listing 3 modul (`node_id`, `timestamp`, `seq`, `temp`, `hum`, `lux`, `battery`, `status`).

### Tabel 3.2 — Observasi Eksekusi Kontainer Docker Compose & Ketahanan Koneksi

Hasil uji aktual pada stack `docker compose` (`local-broker` + `simulated-sender` + `gateway-bridge`):

| Skenario Pengujian | Status Kontainer | Catatan Log `docker compose logs` |
|---|---|---|
| Startup awal (`gateway-bridge` + `local-broker` + `simulated-sender`) | Semua `Up` (`local-broker` `healthy`) | `[GW][MQTT] Terhubung ke broker local-broker:1883`, `[GW][SERIAL] Terhubung ke sumber serial: socket://simulated-sender:5000`, paket `seq=1..12` terpublikasi (`MQTT_SENT`) dan terarsip ke CBOR (`984B`). |
| Sumber serial/USB diputus paksa 10 detik (`docker compose stop simulated-sender`) | `gateway-bridge` tetap `Up` (tidak crash), `local-broker` tetap `Up (healthy)` | `[GW][SERIAL][RETRY] Koneksi serial terputus/gagal (read failed: socket disconnected / Name or service not known). Mencoba ulang dalam 2.0 detik...` |
| Sumber serial/USB disambungkan kembali (`docker compose start simulated-sender`) | Semua `Up` (`gateway-bridge` pulih tanpa restart kontainer) | `[GW][SERIAL] Terhubung ke sumber serial: socket://simulated-sender:5000`, aliran data langsung berlanjut rapi mulai `seq=13`, `Archive=13 rec (1066B) | MQTT_SENT`. |

---

## 2. Jawaban Pertanyaan Analisis Praktikum Minggu 4 (Level C1 – C6)

### 1. [C1 – Mengingat] Fungsi `/dev/ttyUSB0` dan Grup `dialout` di Linux
- **Fungsi `/dev/ttyUSB0`:** Berkas perangkat karakter (*character device node*) pada subsistem TTY kernel Linux yang merepresentasikan antarmuka port serial UART melalui adaptor USB-to-UART (seperti chip CP2102 atau CH340 pada ESP32 DevKitC). Program pengguna (misalnya `pyserial`) membaca dan menulis aliran byte ke mikrokontroler melalui berkas perangkat ini layaknya membaca/menulis berkas biasa.
- **Alasan wajib bergabung dalam grup `dialout`:** Secara bawaan pada distro Linux/Raspberry Pi OS, `/dev/ttyUSB0` dimiliki oleh `root:dialout` dengan izin `crw-rw----` (`0660`). Pengguna non-root yang tidak tergabung dalam grup `dialout` akan ditolak (`PermissionError: [Errno 13] Permission denied`). Menambahkan pengguna ke grup `dialout` (`sudo usermod -aG dialout $USER`) memberikan hak akses baca/tulis port serial secara aman tanpa melanggar prinsip *least privilege* (menghindari menjalankan skrip Python sebagai `sudo`/root).

### 2. [C2 – Memahami] Perbandingan Ukuran Muatan CBOR vs JSON vs Protobuf
Berdasarkan Tabel 3.1 (`JSON = 143 B`, `CBOR = 110 B`, `Protobuf = 50 B`):
- **Mengapa CBOR lebih kecil daripada JSON:** CBOR (*Concise Binary Object Representation*, RFC 8949) menyandikan tipe data secara biner ringkas (misalnya bilangan bulat `1794212500` dan floating-point IEEE 754 tidak lagi ditulis sebagai karakter teks ASCII digit per digit, serta tidak memerlukan tanda kutip, titik dua `:`, koma `,`, dan kurung kurawal teks).
- **Mengapa CBOR masih lebih besar daripada Protobuf, serta metadata yang masih dibawa:** CBOR tetap bersifat *self-describing* (tanpa skema eksternal). Oleh karena itu, setiap paket CBOR masih menyertakan:
  1. **Nama kunci (*field key strings*)** secara penuh dalam setiap pesan (`"node_id"`, `"timestamp"`, `"seq"`, `"temp"`, `"hum"`, `"lux"`, `"battery"`, `"status"`), yang menyumbang puluhan byte berulang pada setiap pengiriman.
  2. **Header tipe mayor (*major type*) dan panjang/info tambahan** pada setiap item map, key, dan value.
  Sebaliknya, Protocol Buffers v3 menggantikan seluruh nama *field* teks menjadi **tag angka (field number + wire type varint 1 byte)** berdasarkan kontrak skema `.proto` yang sudah dikompilasi di pengirim dan penerima, serta menggunakan pengodean *varint* untuk integer sehingga ukurannya turun drastis menjadi `50 B`.

### 3. [C3 – Menerapkan] Modifikasi `gateway_service.py` untuk Pengarsipan CBOR (`telemetry_archive.cbor`)
Implementasi pengarsipan CBOR ditempatkan secara modular pada [`cbor_archiver.py`](../lab03_minggu_04_edge_gateway/cbor_archiver.py) dan dipanggil di dalam `EdgeGateway.process_record()` pada [`gateway_service.py`](../lab03_minggu_04_edge_gateway/gateway_service.py):

```python
# lab03_minggu_04_edge_gateway/cbor_archiver.py
def append_cbor_record(record: dict[str, Any], archive_path: str | Path) -> int:
    """Konversi rekaman dict/JSON menjadi CBOR dan tambahkan ke berkas biner."""
    path = Path(archive_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = cbor2.dumps(record)
    with path.open("ab") as fp:
        fp.write(encoded)
    return len(encoded)
```

Pemanggilan pada `gateway_service.py`:

```python
cbor_bytes_written = append_cbor_record(record, self.archiver_path)
```

**Hasil Eksekusi Aktual 20 Rekaman:**
- Pengujian otomatis (`test_c3_cbor_archive_20_records` dan eksekusi langsung 20 rekaman `build_esp32_payload`) menghasilkan berkas `telemetry_archive.cbor` berisi **20 rekaman** valid dengan ukuran total **1.640 byte** (`82 byte` per rekaman untuk payload 5-field ESP32: `node_id`, `timestamp`, `temp`, `hum`, `battery`).

### 4. [C4 – Menganalisis] Analisis Biaya Kuota Seluler (50 Pos Pantau DAS Air Bengkulu)
Diketahui:
- Jumlah pos pantau = `50 pos`
- Interval pengiriman = setiap `30 detik` $\rightarrow$ `2 paket/menit` = `120 paket/jam` = `2.880 paket/hari/pos`
- Total pengiriman armada (50 pos) = `50 × 2.880 = 144.000 paket/hari`
- Total pengiriman bulanan (30 hari) = `144.000 × 30 = 4.320.000 paket`
- Total pengiriman tahunan (365 hari) = `144.000 × 365 = 52.560.000 paket`
- Tarif kuota seluler = `Rp 25 / KB`

**Perhitungan dengan standar biner jaringan (`1 KB = 1.024 Byte`):**
1. **Payload JSON (`130 B`):**
   - Volume bulanan (30 hari) = `4.320.000 × 130 B = 561.600.000 B = 548.437,50 KB`
   - Biaya bulanan = `548.437,50 × Rp 25 = Rp 13.710.937,50`
   - Volume tahunan (365 hari) = `52.560.000 × 130 B = 6.832.800.000 B = 6.672.656,25 KB`
   - Biaya tahunan = `6.672.656,25 × Rp 25 = Rp 166.816.406,25`

2. **Payload Protobuf (`42 B`):**
   - Volume bulanan (30 hari) = `4.320.000 × 42 B = 181.440.000 B = 177.187,50 KB`
   - Biaya bulanan = `177.187,50 × Rp 25 = Rp 4.429.687,50`
   - Volume tahunan (365 hari) = `52.560.000 × 42 B = 2.207.520.000 B = 2.155.781,25 KB`
   - Biaya tahunan = `2.155.781,25 × Rp 25 = Rp 53.894.531,25`

3. **Selisih Penghematan (JSON − Protobuf, selisih `88 B/paket` atau reduksi `67,69%`):**
   - **Selisih biaya bulanan (30 hari):** `Rp 13.710.937,50 − Rp 4.429.687,50` = **Rp 9.281.250,00 / bulan**
   - **Selisih biaya tahunan (365 hari):** `Rp 166.816.406,25 − Rp 53.894.531,25` = **Rp 112.921.875,00 / tahun**

*(Catatan pembanding dengan standar desimal `1 KB = 1.000 B`: JSON = `Rp 14.040.000/bln` & `Rp 170.820.000/thn`; Protobuf = `Rp 4.536.000/bln` & `Rp 55.188.000/thn`; selisih = **Rp 9.504.000/bulan** dan **Rp 115.632.000/tahun**.)*

### 5. [C5 – Mengevaluasi] Evaluasi `retry loop` Python vs `restart: unless-stopped` Docker
- **Perilaku saat kabel USB / sumber serial dicabut paksa:**
  - Jika skrip Python tidak menangkap `serial.SerialException` / `OSError`, proses kontainer akan *crash* (`exit code 1`), memicu Docker menjalankan kebijakan `restart: unless-stopped` (yang menggunakan *exponential backoff* mulai 100 ms hingga kelipatan detik dan membangun ulang seluruh namespace/proses kontainer dari awal).
  - Dengan adanya **retry loop di dalam `gateway_service.py`**, kontainer tetap hidup (`Up`), koneksi MQTT ke `local-broker` dan database SQLite lokal tetap terbuka tanpa putus, serta port serial dicek ulang setiap `RECONNECT_DELAY` (`2,0 detik`).
- **Kapan *retry loop* Python lebih unggul:**
  1. **Gangguan I/O eksternal yang sering atau sementara** (kabel USB goyang, ESP32 reboot/reset, soket TCP terputus sesaat): *retry loop* hanya mengulang pembukaan port serial tanpa memutus koneksi broker MQTT, tanpa mengulang inisialisasi interpreter Python, dan tanpa memicu *restart loop* / *crash-backoff* Docker.
  2. **Pelestarian *state* di memori dan konsistensi transaksi lokal** (misalnya nomor urut `seq`, koneksi SQLite *Store-and-Forward*, dan status klien MQTT).
  3. Kebijakan `restart: unless-stopped` Docker tetap penting sebagai **lapisan pengaman sekunder (*fail-safe*)** apabila terjadi kegagalan fatal di luar loop (misalnya *OOM kill*, reboot Raspberry Pi, atau *unhandled exception* tak terduga).

### 6. [C6 – Mencipta] Rancangan & Implementasi Offline Store-and-Forward Berbasis SQLite
Rancangan diimplementasikan pada [`store_and_forward.py`](../lab03_minggu_04_edge_gateway/store_and_forward.py) dengan skema tabel persis sesuai spesifikasi modul:
```sql
CREATE TABLE IF NOT EXISTS pending_telemetry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    payload_proto BLOB NOT NULL,
    created_at TEXT NOT NULL
);
```
Alur kerja FIFO pada `OfflineStoreAndForward`:
1. **`enqueue(payload_proto)`**: Ketika koneksi ke broker pusat/MQTT terputus (`publish` gagal), payload biner Protobuf disimpan ke `pending_telemetry` beserta timestamp UTC ISO-8601 (`created_at`).
2. **`flush_fifo(sender_fn)`**: Ketika jaringan pulih, seluruh baris dibaca terurut `ORDER BY id ASC` (menjamin urutan kronologis FIFO). Setiap baris dikirim ulang melalui `sender_fn(payload_proto)`; baris hanya dihapus (`DELETE FROM pending_telemetry WHERE id = ?`) jika pengiriman dikonfirmasi sukses. Jika terjadi putus di tengah *flush*, proses berhenti seketika agar tidak ada paket yang melompati urutan.
3. **Penyelarasan dengan Proposal Proyek Milestone 1 (M1 — FishSlide Kelompok 16):** Pada proyek FishSlide (monitoring cuaca penjemuran ikan via ESP32 -> Edge Gateway -> MQTT/Backend), jaringan Wi-Fi/seluler di area pesisir rentan putus sementara. Komponen `OfflineStoreAndForward` memastikan data sensor hujan/cahaya dan status penutup geser tetap tersimpan aman di Edge Gateway Raspberry Pi dan otomatis disinkronkan secara berurutan ke broker/backend begitu konektivitas pulih.

---

## 3. Ceklis Verifikasi Laboratorium (Bagian 3.3)

| No | Unjuk Kerja yang Diverifikasi | Status | Bukti / Catatan |
|---:|---|---|---|
| 1 | Aliran data serial ESP32 / `simulated_sender.py` berhasil dibaca stabil oleh parser Python tanpa galat framing | Terverifikasi (Simulator TCP & Unit Test) | `test_parse_telemetry_line_discards_corrupt_fragment` & `test_end_to_end_tcp_simulator_to_gateway` lulus; hardware ESP32 fisik memerlukan uji manual. |
| 2 | Kompilasi `telemetry.proto` berhasil dan hasil benchmark JSON vs CBOR vs Protobuf terekam lengkap pada Tabel 3.1 | Lulus | `telemetry_pb2.py` terkompilasi; benchmark aktual: JSON `143B`, CBOR `110B`, Proto `50B`. |
| 3 | Stack Docker Compose (`gateway-bridge` + `local-broker`) berjalan stabil dan lolos uji pemulihan koneksi Tabel 3.2 | Lulus (Simulator TCP Docker) | Semua kontainer `Up`, uji putus 10 detik & sambung kembali pulih otomatis pada `seq=13` (lihat Tabel 3.2). Uji cabut kabel USB ESP32 fisik memerlukan perangkat keras. |
| 4 | Rancangan C6 (SQLite Store-and-Forward) terdokumentasi dan diselaraskan dengan Proposal Proyek Milestone 1 (M1) | Lulus | Terimplementasi di `store_and_forward.py`, teruji FIFO pada `test_c6_sqlite_store_and_forward_fifo`, dan terdokumentasi pada Bagian 2.6 di atas. |
