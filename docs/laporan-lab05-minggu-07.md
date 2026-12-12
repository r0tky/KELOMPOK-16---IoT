# Laporan Praktikum Lab-5 (Minggu Ke-7) — Teknologi IoT

**Topik:** Server/Klien CoAP (`aiocoap`) & Benchmarking Tiga Protokol (`tc netem`)  
**Mata Kuliah:** Teknologi Internet of Things (IoT) — Prodi S1 Informatika FT UNIB  
**Kelompok / Anggota:** `[ISI NAMA KELOMPOK & NIM ANGGOTA]`  
**Tanggal Pengujian:** `[ISI TANGGAL]`

---

## 3.1 Tabel Pengamatan Eksperimen Laboratorium

> [!IMPORTANT]
> Isi seluruh sel `[ISI]` di bawah ini **berdasarkan hasil eksekusi aktual** dari `benchmark_results.csv` setelah menjalankan Skenario A, B, dan C pada kontainer Docker.

### Tabel 3.1 — Hasil Benchmarking Skenario A (Baseline 0% Loss) vs Skenario B (5% Loss, 100 ms)

| Protokol | A: P50 (ms) | A: P95 (ms) | B: Sukses (%) | B: P50 (ms) | B: P95 (ms) |
| --- | :---: | :---: | :---: | :---: | :---: |
| HTTP POST (Close) | `[ISI]` | `[ISI]` | `[ISI]` % | `[ISI]` | `[ISI]` |
| HTTP POST (Keep-Alive) | `[ISI]` | `[ISI]` | `[ISI]` % | `[ISI]` | `[ISI]` |
| MQTT QoS 0 | `[ISI]` | `[ISI]` | `[ISI]` % | `[ISI]` | `[ISI]` |
| MQTT QoS 1 | `[ISI]` | `[ISI]` | `[ISI]` % | `[ISI]` | `[ISI]` |
| CoAP CON | `[ISI]` | `[ISI]` | `[ISI]` % | `[ISI]` | `[ISI]` |
| CoAP NON | `[ISI]` | `[ISI]` | `[ISI]` % | `[ISI]` | `[ISI]` |

### Tabel 3.2 — Hasil Benchmarking Skenario C (Sinyal Buruk: Loss 15%, Delay 200 ms ± 50 ms)

| Protokol (Skenario C) | Sukses (%) | Mean (ms) | P50 (ms) | P95 (ms) | AppHdr (B) |
| --- | :---: | :---: | :---: | :---: | :---: |
| HTTP POST (Close) | `[ISI]` | `[ISI]` | `[ISI]` | `[ISI]` | ≈ 185 |
| HTTP POST (Keep-Alive) | `[ISI]` | `[ISI]` | `[ISI]` | `[ISI]` | ≈ 185 |
| MQTT QoS 0 | `[ISI]` | `[ISI]` | `[ISI]` | `[ISI]` | ≈ 32 |
| MQTT QoS 1 | `[ISI]` | `[ISI]` | `[ISI]` | `[ISI]` | ≈ 34 |
| CoAP CON | `[ISI]` | `[ISI]` | `[ISI]` | `[ISI]` | ≈ 18 |
| CoAP NON | `[ISI]` | `[ISI]` | `[ISI]` | `[ISI]` | ≈ 18 |

---

## 3.2 Pertanyaan Analisis Laporan Praktikum Lab-5 (Level C1 – C6)

### 1. [C1 – Mengingat] Resource Discovery (`GET /.well-known/core`) & Makna Atribut RFC 6690 / RFC 7252

**Keluaran Aktual `GET /.well-known/core`:**

```text
[TEMPELKAN OUTPUT AKTUAL DARI:
--mode discover]
```

**Penjelasan Makna Atribut (RFC 6690 & RFC 7252):**

- **`obs` (Observable — RFC 6690 / RFC 7641 Section 7):** Atribut *target attribute* tanpa nilai (flag) pada CoRE Link Format (`</sensor/water>;...;obs`). Keberadaan `obs` menandakan bahwa resource tersebut mendukung mekanisme CoAP Observe sehingga klien dapat mendaftar untuk menerima pembaruan status secara otomatis (*push notification*) tanpa perlu melakukan *polling* berulang.
- **`ct=50` (Content-Format — RFC 6690 Section 4.1 & RFC 7252 Section 12.3):** Menunjukkan tipe representasi media (*Content-Format*) yang didukung atau dikembalikan oleh resource. Dalam CoAP Content-Formats Registry (RFC 7252 Tabel 9), kode numerik **`50`** merepresentasikan **`application/json`**.
- **`rt` (Resource Type — RFC 6690 Section 3.1):** Mendefinisikan tipe semantik dari sebuah resource agar klien dapat mengenali fungsi resource secara mesin-terbaca (*machine-readable*), misalnya `rt="unib.sensor.water"` untuk sensor ketinggian air, `rt="unib.actuator.siren"` untuk aktuator sirene, dan `rt="unib.sensor.battery"` untuk sensor baterai.

---

### 2. [C2 – Memahami] Mekanisme CoAP Observe (RFC 7641) di Atas UDP Tanpa Broker Terpusat

Pada **CoAP Observe (RFC 7641)**, mekanisme *publish-subscribe* berjalan **langsung secara *point-to-point* antara klien (observer) dan server (subject)** di atas protokol UDP tanpa perantara broker terpusat seperti pada MQTT:

1. **Registrasi Observer (`Observe: 0`):** Klien mengirimkan permintaan `GET /sensor/water` yang menyertakan opsi CoAP `Observe` bernilai `0` serta pengenal **`Token`** unik.
2. **Pencatatan Relasi di Server:** Server (`ObservableResource` pada `aiocoap`) menyimpan pasangan `(alamat IP:port UDP klien, Token)` ke dalam daftar observer aktif, lalu segera membalas dengan representasi status awal beserta opsi `Observe` (nomor urut awal).
3. **Notifikasi Periodik Otomatis (`updated_state()`):** Pada `WaterLevelResource.periodic_notify()`, setiap 3 detik server memperbarui nilai `self.water_cm`, menaikkan `self.seq`, dan memanggil `self.updated_state()`. Panggilan ini memicu `aiocoap` mendorong pesan respons baru (dengan nomor urut opsi `Observe` yang terus bertambah untuk deteksi *reordering*/duplikasi di UDP serta `Token` yang sama) langsung ke seluruh alamat UDP klien yang terdaftar.
4. **Perbedaan dengan MQTT:** Pada MQTT, perangkat sensor harus memublikasikan pesan melalui TCP ke broker pusat (*Mosquitto*) yang kemudian mendistribusikannya ke *subscriber*. Pada CoAP Observe, server IoT itu sendiri memegang daftar observer dan langsung mendorong pembaruan lewat UDP, sehingga menghilangkan kebutuhan broker terpusat dan memangkas *overhead* koneksi TCP.

**Bukti Log Pengujian `observe` (Terverifikasi):**

```text
[OBS PUSH] {"sensor": "water_level", "seq": 4, "water_cm": 162.6, "unit": "cm"}
[OBS PUSH] {"sensor": "water_level", "seq": 5, "water_cm": 125.1, "unit": "cm"}
[OBS PUSH] {"sensor": "water_level", "seq": 6, "water_cm": 116.3, "unit": "cm"}
[OBS PUSH] {"sensor": "water_level", "seq": 7, "water_cm": 122.9, "unit": "cm"}
[OBS PUSH] {"sensor": "water_level", "seq": 8, "water_cm": 169.3, "unit": "cm"}
[OBS PUSH] {"sensor": "water_level", "seq": 9, "water_cm": 120.5, "unit": "cm"}
[OBS PUSH] {"sensor": "water_level", "seq": 10, "water_cm": 117.9, "unit": "cm"}
```

**Bukti Log `PUT /actuator/siren`:**

```text
[TEMPELKAN OUTPUT AKTUAL --mode put --payload ON]
```

---

### 3. [C3 – Menerapkan] Grafik Perbandingan P50 vs P95 RTT dan Delivery Ratio

Grafik dihasilkan dari `benchmark_results.csv` menggunakan skrip [`plot_benchmark.py`](../lab_minggu_07_coap_benchmark/plot_benchmark.py):

```bash
docker exec -it lab5_bench_client python3 plot_benchmark.py --input benchmark_results.csv --out-dir charts
docker cp lab5_bench_client:/app/charts ./charts
```

- Grafik (a) **P50 vs P95 RTT (ms)** pada Skenario A, B, C:
  `![Perbandingan P50 vs P95 RTT](../charts/rtt_p50_p95.png)`
- Grafik (b) **Delivery Ratio (%)** pada Skenario A, B, C:
  `![Perbandingan Delivery Ratio](../charts/delivery_ratio.png)`

---

### 4. [C4 – Menganalisis] Degradasi HTTP POST (Close) & Lonjakan P95 RTT CoAP CON pada Skenario C

> [!NOTE]
> Lengkapi poin angka persentase sukses, Mean, P50, dan P95 pada paragraf di bawah sesuai nilai aktual pada **Tabel 3.2**.

- **Perbandingan Ringkas Skenario C (Loss 15%, Delay 200 ms ± 50 ms):**
  - HTTP POST (Close): Sukses `[ISI]%`, P50 `[ISI] ms`, P95 `[ISI] ms`
  - MQTT QoS 1: Sukses `[ISI]%`, P50 `[ISI] ms`, P95 `[ISI] ms`
  - CoAP CON: Sukses `[ISI]%`, P50 `[ISI] ms`, P95 `[ISI] ms`
  - CoAP NON: Sukses `[ISI]%`, P50 `[ISI] ms`, P95 `[ISI] ms`

- **Mengapa `HTTP POST (Close)` mengalami degradasi terparah:**
  1. Setiap permintaan memaksa pembukaan koneksi TCP baru (*3-way handshake* `SYN -> SYN-ACK -> ACK`), pengiriman request + header HTTP (`≈ 185 B`), respons server, dan penutupan koneksi (`FIN/ACK`), sehingga membutuhkan minimal **2+ RTT** per transaksi (pada delay 200 ms, baseline saja sudah ~400+ ms sebelum memperhitungkan *loss*).
  2. Ketika *packet loss* mencapai 15%, hilangnya paket `SYN`, `SYN-ACK`, atau segmen data memicu **TCP Retransmission Timeout (RTO)** (umumnya mulai 1 detik lalu *exponential backoff*) pada fase *handshake* maupun *payload*, ditambah *head-of-line blocking* TCP, yang membuat Mean dan P95 RTT melambung tinggi dan sebagian permintaan gagal melewati *timeout* klien 4,5 detik.

- **Mengapa P95 RTT `CoAP CON` melonjak drastis di atas 2.000 ms:**
  1. Pesan Confirmable (`CON`) CoAP (RFC 7252 Section 4.2) menggunakan parameter transmisi default `ACK_TIMEOUT = 2.0 s` dan `ACK_RANDOM_FACTOR = 1.5`, sehingga waktu tunggu awal sebelum pengiriman ulang pertama berada pada rentang **2,0 s – 3,0 s** (2.000–3.000 ms), lalu berlipat ganda (*exponential backoff*) pada percobaan ulang berikutnya.
  2. Dengan *packet loss* 15% dua arah (paket `CON` atau `ACK` berpeluang hilang ~27,75% per transaksi: $1 - 0.85^2 = 0.2775$), lebih dari seperempat permintaan mengalami minimal satu kali *retransmission*. Oleh karena itu, persentil ke-95 (P95) pasti berada pada kelompok transaksi yang mengalami *retransmission*, sehingga melonjak melewati **2.000 ms**.
  3. Sebaliknya, `CoAP NON` tidak melakukan pengiriman ulang (`ACK`), sehingga latensi transaksi yang berhasil tetap dekat 1 RTT (~200–250 ms), namun *delivery ratio*-nya turun secara langsung mengikuti tingkat kehilangan paket dua arah.

---

### 5. [C5 – Mengevaluasi] Rekomendasi Protokol Berbasis Bukti Empiris

1. **(a) Jaringan Peringatan Dini Banjir DAS Air Bengkulu (syarat latensi alarm < 3 detik):**
   - **Rekomendasi:** **`CoAP CON`** (untuk pengiriman alarm/perintah kritis dengan jaminan penerimaan) atau **`MQTT QoS 1`** dengan koneksi persisten (*keep-alive*) jika arsitektur sudah mengandalkan broker terpusat dan konektivitas seluler 3G/4G.
   - **Justifikasi Kuantitatif:** Pada kondisi normal hingga seluler menengah (Skenario A & B), `CoAP CON` memiliki P50 `[ISI] ms` dan P95 `[ISI] ms` (< 3.000 ms) dengan *delivery ratio* `[ISI]%` serta *header* hanya **18 B** (jauh lebih ringan dibanding HTTP ~185 B). Namun pada Skenario C (loss 15%), P95 `CoAP CON` melonjak ke `[ISI] ms` (> 2.000–3.000 ms) akibat RTO 2 detik; sehingga batas latensi `< 3 s` perlu disesuaikan dengan profil *loss* lapangan. *(Sesuaikan pilihan akhir antara CoAP CON vs MQTT QoS 1 dengan angka P95 aktual Tabel 3.1 & 3.2 kelompok Anda.)*

2. **(b) 1.000 Sensor Baterai 5 Tahun di Perkebunan Terpencil Berbasis NB-IoT:**
   - **Rekomendasi:** **`CoAP NON`** (atau **`CoAP CON`** hanya untuk paket status kritis/konfigurasi jarang).
   - **Justifikasi Kuantitatif:** Pada NB-IoT dengan *bandwidth* sangat sempit dan target umur baterai 5 tahun, efisiensi ukuran paket dan durasi radio aktif (*time-on-air*) paling menentukan. `CoAP` memiliki *Application Header* hanya **18 B** (lebih hemat ~90% dibanding HTTP **185 B** dan ~44% dibanding MQTT QoS 0/1 **32–34 B**), berjalan di atas **UDP** tanpa *overhead* `TCP 3-way handshake` maupun pemeliharaan sesi *keep-alive* seperti MQTT/HTTP Keep-Alive. Dengan `CoAP NON`, sensor cukup bangun (*wake-up*), mengirim 1 datagram UDP tanpa menunggu `ACK` atau *retransmission* berkepanjangan (P50 `[ISI] ms`, P95 `[ISI] ms`), lalu segera kembali ke *deep sleep*—meminimalkan konsumsi energi untuk 1.000 node.

---

### 6. [C6 – Mencipta] Penambahan Resource `/sensor/battery` pada `coap_server.py`

Resource baru `BatteryResource` telah ditambahkan pada [`coap_server.py`](../lab_minggu_07_coap_benchmark/coap_server.py) di path `/sensor/battery` dengan dukungan:
- **`GET /sensor/battery`**: mengembalikan JSON berisi `voltage_v`, `battery_pct`, `low_batt_v`, dan `low_battery_alert`.
- **`PUT /sensor/battery`**: mengubah ambang batas `low_batt_v` (mendukung payload JSON `{"low_batt_v": 3.4}` maupun angka float teks `3.4`).

**Cuplikan Kode `BatteryResource` (`coap_server.py`):**

```python
class BatteryResource(resource.Resource):
    """Resource C6 /sensor/battery untuk GET status baterai & PUT ambang low_batt_v."""

    def __init__(self) -> None:
        super().__init__()
        self.min_v = 3.0
        self.max_v = 4.2
        self.low_batt_v = 3.3
        self.voltage_v = 3.85

    def get_link_description(self) -> dict[str, str]:
        return {
            "title": "Battery Sensor",
            "rt": "unib.sensor.battery",
            "ct": "50",
        }
```

*(Lihat implementasi penuh pada `lab_minggu_07_coap_benchmark/coap_server.py`.)*

**Bukti Pengujian C6 (Discovery, GET, dan PUT):**

```text
[TEMPELKAN OUTPUT AKTUAL DARI:
1. --mode discover (menampilkan </sensor/battery>;title="Battery Sensor";rt="unib.sensor.battery";ct="50")
2. --mode get --path /sensor/battery
3. --mode put --path /sensor/battery --payload 3.5
4. --mode get --path /sensor/battery]
```

---

## 3.3 Ceklis Verifikasi Laboratorium

| No | Unjuk Kerja yang Diverifikasi Asisten Laboratorium | Status |
| :---: | --- | :---: |
| 1 | Empat kontainer Lab-5 aktif; uji `/.well-known/core`, `PUT /actuator/siren`, dan `Observe` berjalan tanpa galat. | `[ ]` Lulus |
| 2 | Eksperimen `tc netem` (Skenario A, B, C) berhasil dijalankan, data tersimpan ke CSV, dan aturan `tc` telah di-reset. | `[ ]` Lulus |
| 3 | Grafik P50/P95 RTT & Delivery Ratio (C3) tersaji lengkap dan interpretasi perbandingan protokol valid secara statistik. | `[ ]` Lulus |
| 4 | Resource baru C6 (`/sensor/battery`) terdaftar di `/.well-known/core` dan kode + laporan telah di-push ke Git kelompok. | `[ ]` Lulus |
