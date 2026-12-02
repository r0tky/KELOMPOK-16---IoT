# Laporan Praktikum Lab-4 (Minggu ke-6)
**Topik:** Broker Mosquitto 2.0, MQTT Pub/Sub, QoS 0/1/2, Retained Message, Persistent Session, LWT, & ESP32 Wokwi  
**Sumber Panduan:** [Praktikum_Minggu_06_MQTT_Broker_QoS_LWT.pdf](file:///c:/IoT/Minggu%206/Praktikum_Minggu_06_MQTT_Broker_QoS_LWT.pdf)

> **Catatan Kejujuran Data:** Pada mesin pengembangan saat ini, Docker Desktop dan Mosquitto lokal tidak terpasang sehingga eksekusi `docker compose up` dan simulasi interaktif Wokwi belum dijalankan langsung di mesin ini. Seluruh hasil eksperimen broker Mosquitto aktual ditandai **`BELUM DIUJI`** agar tidak ada data fiktif. Verifikasi otomatis skrip Python terhadap broker uji TCP lokal (`tests/test_mqtt_tools.py`) serta kompilasi firmware ESP32 (`pio run`) dicatat sesuai hasil eksekusi nyata.

---

## 1. Tabel Pengamatan Eksperimen Laboratorium

### Tabel 3.1 — Observasi Paket Kontrol QoS 0/1/2 & Pengukuran Waktu Eksekusi LWT

| Skenario Pengujian | Hasil Terukur | Urutan Paket Kontrol / Bukti Log Mosquitto |
| :--- | :--- | :--- |
| **Publikasi QoS 0** | `BELUM DIUJI` (di Mosquitto Docker)<br>*(Terverifikasi di mock broker Python: 1 pesan, 0 `PUBACK` untuk payload telemetri)* | `BELUM DIUJI` (di Mosquitto Docker) |
| **Publikasi QoS 1** | `BELUM DIUJI` (di Mosquitto Docker)<br>*(Terverifikasi di mock broker Python: `PUBLISH` -> `PUBACK`)* | `BELUM DIUJI` (di Mosquitto Docker) |
| **Publikasi QoS 2** | `BELUM DIUJI` (di Mosquitto Docker)<br>*(Terverifikasi di mock broker Python: `PUBLISH` -> `PUBREC` -> `PUBREL` -> `PUBCOMP`)* | `BELUM DIUJI` (di Mosquitto Docker) |
| **Crash LWT (Keep-Alive=10s)** | $\Delta t = \text{BELUM DIUJI}$ detik *(t_crash & t_LWT diisi saat uji Docker Mosquitto)* | `BELUM DIUJI` (di Mosquitto Docker) |

### Tabel 3.2 — Observasi Retained Message & Persistent Session (`clean_session=False`)

| Pengujian Mekanisme | Hasil / Flag | Penjelasan Perilaku Broker Mosquitto |
| :--- | :--- | :--- |
| **Subscriber baru gabung setelah LWT** | Flag RETAINED: `BELUM DIUJI` | `BELUM DIUJI` — Akan diverifikasi dengan menjalankan ulang `mqtt_monitor_sub.py` setelah crash LWT dan mengamati tag `[RETAINED]`. |
| **Persistent Session (kirim 4 pesan QoS 1)** | SessionPresent: `BELUM DIUJI`<br>Pesan diterima: `BELUM DIUJI` | `BELUM DIUJI` — Akan diverifikasi dengan `--persistent --client-id tim01-sub --qos 1`, Ctrl+C, kirim 4 pesan QoS 1, lalu konek ulang. |
| **Persistent Session (kirim 4 pesan QoS 0)** | Pesan diterima: `BELUM DIUJI` | `BELUM DIUJI` — Akan diverifikasi dengan mengirim 4 pesan `--qos 0` saat subscriber offline pada Client ID persisten yang sama. |

---

## 2. Jawaban Pertanyaan Analisis (C1 – C6)

### C1 — Mengingat: Paket Kontrol QoS 2 & Penghapusan Retained Message
1. **Keempat paket kontrol jabat tangan QoS 2 secara berurutan:**
   1) `PUBLISH` (dari pengirim ke penerima)
   2) `PUBREC` (*Publish Received*, dari penerima ke pengirim)
   3) `PUBREL` (*Publish Release*, dari pengirim ke penerima)
   4) `PUBCOMP` (*Publish Complete*, dari penerima ke pengirim)
2. **Cara menghapus Retained Message yang tersimpan permanen di broker Mosquitto:**
   Publikasikan pesan ber-**payload kosong (`0 byte`)** dengan bendera **`retain = true`** ke topik yang sama, misalnya:
   ```bash
   python python_tools/mqtt_device_sim.py --clear-retained
   ```
   atau via MQTT Explorer dengan menekan tombol *Clear retained*, atau via `mosquitto_pub -h 127.0.0.1 -t "<topik>" -n -r`.

### C2 — Memahami: Penutupan Sopan (`Ctrl+C`) vs Mode `--crash-after 15`
- Pada **penutupan sopan (`Ctrl+C`)**, klien memanggil `client.disconnect()` sehingga mengirimkan paket kontrol `DISCONNECT` ke broker sebelum menutup koneksi TCP. Sesuai spesifikasi OASIS MQTT, penerimaan paket `DISCONNECT` menandakan penutupan normal, sehingga broker **membatalkan dan membuang pesan LWT** yang telah didaftarkan saat `CONNECT`.
- Pada **mode `--crash-after 15`**, simulator memanggil `os._exit(1)` yang langsung menghentikan proses OS **tanpa mengirim paket `DISCONNECT`**. Broker mendeteksi pemutusan tidak normal tersebut (baik melalui penutupan socket mendadak maupun habisnya batas `Keep-Alive`) lalu **menerbitkan pesan LWT `offline`** dengan `retain=true`.

### C3 — Menerapkan: Perbandingan $\Delta t$ LWT & Penentuan QoS Akhir
- **Pengukuran $\Delta t = t_{\text{LWT}} - t_{\text{crash}}$:** `BELUM DIUJI` pada broker Mosquitto Docker (menunggu eksekusi aktual di mesin ber-Docker). Secara teori standar OASIS MQTT 3.1.1, jika koneksi putus secara senyap (*half-open TCP*, paket hilang tanpa TCP FIN/RST), broker menunggu hingga $1{,}5 \times T_{\text{KA}} = 1{,}5 \times 10\text{ detik} = 15\text{ detik}$ sebelum memicu LWT. *(Catatan teknis: apabila pengujian dilakukan di `127.0.0.1`, `os._exit(1)` menyebabkan OS menutup file descriptor socket dan mengirim TCP FIN/RST seketika sehingga Mosquitto dapat memicu LWT lebih cepat dari 15 detik; bandingkan hasil terukur aktual pada Tabel 3.1 saat demonstrasi.)*
- **QoS akhir jika Publisher = QoS 2 dan Subscriber = QoS 1:**
  Sesuai aturan *QoS downgrade* protokol MQTT, QoS pengiriman ke subscriber adalah nilai minimum antara QoS publikasi dan QoS langganan:
  $$\text{QoS}_{\text{akhir}} = \min(\text{QoS}_{\text{pub}}, \text{QoS}_{\text{sub}}) = \min(2, 1) = 1$$
  Jadi subscriber menerima pesan dengan **QoS 1** (`PUBLISH` + `PUBACK`).

### C4 — Menganalisis: Perilaku Antrean Persistent Session pada QoS 0 vs QoS 1
Berdasarkan spesifikasi MQTT untuk *Persistent Session* (`clean_session=False`):
- Pesan **`--qos 0`** bersifat *fire-and-forget* tanpa jaminan pengiriman dan tidak membutuhkan penyimpanan status pengiriman di broker. Karena itu, saat subscriber sedang offline, broker Mosquitto **tidak mengantrekan** pesan QoS 0 ke memori/disk sesi.
- Pesan **`--qos 1`** (*at least once*) wajib dijamin pengirimannya selama sesi subscriber masih terdaftar (`SessionPresent=True`). Broker menyimpan pesan QoS 1 di antrean sesi klien (`persistence true`) saat offline dan mengirimkannya berurutan segera setelah subscriber terhubung ulang menggunakan `client_id` yang sama.
*(Verifikasi aktual jumlah pesan pada Mosquitto Docker masih berstatus `BELUM DIUJI` di Tabel 3.2.)*

### C5 — Mengevaluasi: Keep-Alive = 2 Detik untuk Node Kebun Kopi Berbaterai 18650
Menetapkan `Keep-Alive = 2 detik` untuk node lapangan bertenaga baterai 18650 adalah keputusan yang **tidak tepat**:
1. **Konsumsi Daya & Umur Baterai:** Setiap 2 detik radio Wi-Fi harus aktif mengirim `PINGREQ` dan menunggu `PINGRESP`, sehingga ESP32 tidak bisa masuk ke mode *deep sleep* (yang biasanya menarik mikrowatt dibanding puluhan–ratusan miliampere saat Wi-Fi aktif). Baterai 18650 akan habis dalam hitungan jam/hari alih-alih minggu/bulan.
2. **Overhead Trafik & False Positive LWT:** Dalam kondisi jaringan kebun yang rentan fluktuasi sinyal, batas deteksi $1{,}5 \times 2 = 3\text{ detik}$ sangat mudah memicu status `offline` palsu akibat jitter sesaat.
3. **Rekomendasi:** Gunakan `Keep-Alive` yang lebih longgar (mis. 60–120 detik) untuk perangkat *always-on*, atau gunakan arsitektur *deep sleep* dengan interval bangun periodik dan pemantauan *heartbeat/timeout* di sisi server.

### C6 — Mencipta: Logika Peringatan Kering Otomatis & Fail-Safe Pompa Lokal
Modifikasi telah diimplementasikan pada [esp32_wokwi/src/main.cpp](file:///c:/IoT/Minggu%206/esp32_wokwi/src/main.cpp):
- **Deteksi & Aktivasi Lokal Independen:** Fungsi `evaluateLocalDrySoilSafetyC6()` dijalankan setiap 500 ms pada `loop()` sebelum pengecekan status Wi-Fi/MQTT. Jika `soil_moisture_pct < 30.0`, pin `PIN_PUMP_LED` (GPIO 26) langsung diset `HIGH` meskipun Wi-Fi/MQTT terputus atau server belum mengirim perintah.
- **Peringatan JSON Non-Retained (`.../alert`):** Saat transisi pertama menuju kondisi kering, `pendingDryAlertPublish` diaktifkan dan mengirim payload JSON ke `unib/<GROUP_ID>/<PROJECT_ID>/<NODE_ID>/alert` dengan `retain=false`.
- **Pencegahan Spam Alert (Latch + Hysteresis):** Bendera `dryAlertLatched` mencegah pengiriman alert berulang selama tanah masih kering. Bendera hanya direset setelah kelembapan tanah pulih ke $\ge 35{,}0\%$ (`SOIL_RECOVERY_THRESHOLD_PCT`), sehingga kejadian kering berikutnya tetap dapat terdeteksi.
- **Dokumen Desain Topik:** Tersedia pada [docs/desain-topik-mqtt.md](file:///c:/IoT/Minggu%206/docs/desain-topik-mqtt.md).

---

## 3. Ceklis Verifikasi Laboratorium (Bagian 3.3) & Catatan Pengujian

| No | Unjuk Kerja yang Diverifikasi Asisten | Status | Keterangan Aktual |
| :---: | :--- | :---: | :--- |
| 1 | Broker Mosquitto Docker aktif dan mahasiswa berhasil membuktikan pencocokan wildcard `+` dan `#` pada MQTT Explorer/CLI. | `NOT TESTED` | File `docker-compose.yml` & `mosquitto.conf` siap; pencocokan wildcard `+`/`#` teruji di level unit test Python (`test_mqtt_tools.py`), menunggu run Docker Mosquitto. |
| 2 | Log transaksi QoS 0/1/2 dan pembuktian Persistent Session terekam lengkap sesuai Tabel 3.1–3.2. | `NOT TESTED` | Skrip `mqtt_monitor_sub.py` & `mqtt_device_sim.py` lulus uji paket kontrol pada mock broker Python (`test_mqtt_tools.py`), menunggu perekaman log aktual Mosquitto Docker. |
| 3 | Eksperimen `--crash-after` berhasil memicu LWT offline berstatus RETAINED tepat setelah $\approx 1{,}5 \times T_{\text{KA}}$. | `NOT TESTED` | Mekanisme `will_set` + `os._exit(1)` tanpa `DISCONNECT` lulus uji Python (`test_mqtt_tools.py`), menunggu pengukuran $\Delta t$ aktual di Mosquitto Docker. |
| 4 | Kendali LED irigasi ESP32 Wokwi dari MQTT Explorer + modifikasi C6 berfungsi dan telah di-*push* ke Git kelompok. | `NOT TESTED` | Firmware `esp32_wokwi` berhasil dikompilasi bersih dengan PlatformIO (`firmware.bin`/`firmware.elf` tersedia); simulasi Wokwi + MQTT Explorer & `git push` perlu dijalankan secara interaktif. |
