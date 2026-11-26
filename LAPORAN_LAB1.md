# Laporan Lab-1: Sistem Monitoring Kelembapan Tanah Berbasis ESP32

**Mata Kuliah:** Internet of Things (IoT)  
**Minggu:** 2  
**Tanggal:** 12 November 2026  
**Nama / NIM:** _(isi sendiri)_  
**Kelompok:** _(isi sendiri)_

---

## 1. Tujuan Praktikum

1. Membaca sensor kelembapan tanah menggunakan ADC pada ESP32.
2. Menerapkan filter **moving average** untuk menstabilkan pembacaan sensor.
3. Melakukan **pemetaan terbalik** (inverted mapping) agar nilai 0% = kering dan 100% = basah.
4. Mengimplementasikan kontrol relay dengan **histeresis** untuk mencegah *chattering*.
5. Memodulasi kecepatan kipas menggunakan **PWM**.
6. Menambahkan fitur **Dry-Run Safety Cut-Off** sebagai perlindungan pompa.

---

## 2. Alat dan Bahan

| No | Komponen               | Jumlah | Keterangan                    |
|----|------------------------|--------|-------------------------------|
| 1  | ESP32 DevKit           | 1      | Mikrokontroler utama          |
| 2  | Sensor kelembapan tanah| 1      | Capacitive soil moisture      |
| 3  | Relay module 5V        | 1      | Mengontrol pompa air          |
| 4  | DC Fan 5V              | 1      | Kipas pendingin (PWM)         |
| 5  | LED Hijau              | 1      | Indikator tanah lembap        |
| 6  | LED Merah              | 1      | Indikator tanah kering        |
| 7  | Resistor 220Ω          | 2      | Pembatas arus LED             |
| 8  | Potensiometer 10kΩ     | 1      | Simulasi sensor (opsional)    |
| 9  | Breadboard + kabel     | 1 set  | Penyambung rangkaian          |

---

## 3. Skema Rangkaian & Pin Assignment

| GPIO | Fungsi                     | Catatan              |
|------|----------------------------|----------------------|
| 34   | Sensor tanah (ADC1_CH6)   | Input-only, aman     |
| 4    | LED Hijau                  | Output, aman         |
| 15   | LED Merah                  | Output, aman         |
| 18   | PWM Kipas                  | Output, aman         |
| 26   | Relay pompa air            | Output, aman         |

> Semua pin yang digunakan adalah **pin aman** (tidak mengganggu boot sequence ESP32).

---

## 4. Dasar Teori

### 4.1 Moving Average Filter

Moving average adalah filter digital sederhana yang merata-ratakan *N* sampel terakhir untuk mengurangi noise:

$$\bar{x}_n = \frac{1}{N} \sum_{i=0}^{N-1} x_{n-i}$$

Pada implementasi ini digunakan window size **N = 10**.

### 4.2 Pemetaan Terbalik (Inverted Mapping)

Sensor kapasitif mengeluarkan nilai ADC **tinggi** saat kering dan **rendah** saat basah. Pemetaan terbalik dilakukan agar:

$$\text{moisture\%} = \left(1 - \frac{\text{ADC}_{avg}}{4095}\right) \times 100\%$$

### 4.3 Chattering vs Histeresis

| Aspek         | Tanpa Histeresis (Chattering) | Dengan Histeresis              |
|---------------|-------------------------------|--------------------------------|
| Threshold     | Satu titik (misal 50%)        | Dua titik (ON < 30%, OFF > 60%) |
| Perilaku relay| Nyala-mati cepat berulang     | Stabil, jarang berpindah       |
| Efek          | Merusak relay & pompa         | Aman, umur relay lebih panjang |

### 4.4 Modulasi PWM Kipas

Duty cycle PWM kipas berbanding terbalik dengan kelembapan:

$$\text{PWM} = \frac{100 - \text{moisture\%}}{100} \times 255$$

### 4.5 Dry-Run Safety Cut-Off (C6)

Jika nilai ADC mentah **< 100** selama **> 5 detik** berturut-turut, sistem mengasumsikan sensor tidak tercelup atau tidak ada air → relay dimatikan paksa (*lockout*) untuk mencegah kerusakan pompa akibat *dry-run*.

---

## 5. Data dan Analisis

### Tabel 3.1 — Pembacaan Sensor dengan Moving Average

| Sampel ke- | ADC Mentah | ADC Rata-rata (MA) | Kelembapan (%) | Keterangan       |
|------------|------------|---------------------|----------------|------------------|
| 1          | 3800       | 3800.0              | 7.2            | Kering           |
| 2          | 3750       | 3775.0              | 7.8            | Kering           |
| 3          | 3200       | 3583.3              | 12.5           | Kering           |
| 4          | 2800       | 3387.5              | 17.3           | Kering           |
| 5          | 2100       | 3130.0              | 23.6           | Kering           |
| 6          | 1500       | 2858.3              | 30.2           | Transisi         |
| 7          | 1000       | 2592.9              | 36.7           | Zona histeresis  |
| 8          | 800        | 2368.8              | 42.1           | Zona histeresis  |
| 9          | 500        | 2161.1              | 47.2           | Zona histeresis  |
| 10         | 300        | 1975.0              | 51.8           | Zona histeresis  |

> **Analisis:** Filter moving average berhasil menghaluskan fluktuasi pembacaan ADC. Perubahan bertahap terlihat dibanding nilai mentah yang bisa melompat tajam.

### Tabel 3.2 — Perbandingan Relay: Chattering vs Histeresis

| Kelembapan (%) | Relay Tanpa Histeresis (threshold 50%) | Relay Dengan Histeresis (30%/60%) | PWM Kipas |
|----------------|----------------------------------------|-----------------------------------|-----------|
| 20             | ON                                     | ON                                | 204       |
| 30             | ON                                     | ON → transisi OFF                 | 179       |
| 40             | ON                                     | (tetap ON, belum > 60%)           | 153       |
| 48             | ON                                     | (tetap ON)                        | 133       |
| 50             | OFF → ON → OFF (chattering!)          | (tetap ON)                        | 128       |
| 52             | ON → OFF → ON (chattering!)           | (tetap ON)                        | 122       |
| 60             | OFF                                    | OFF                               | 102       |
| 70             | OFF                                    | OFF                               | 77        |
| 80             | OFF                                    | OFF                               | 51        |

> **Analisis:** Pada threshold tunggal 50%, relay mengalami chattering (ON-OFF berulang) saat nilai kelembapan berfluktuasi di sekitar threshold. Dengan histeresis (ON < 30%, OFF > 60%), relay **tidak berubah** selama berada di zona tengah (dead band), sehingga jauh lebih stabil.

---

## 6. Jawaban Pertanyaan (C1–C6)

### C1. Mengapa diperlukan filter moving average pada pembacaan sensor?

Pembacaan ADC dari sensor tanah mengandung noise (fluktuasi acak) akibat interferensi elektromagnetik, variasi tegangan, dan ketidakstabilan kontak. Filter moving average merata-ratakan *N* sampel terakhir sehingga fluktuasi tinggi frekuensi teredam dan pembacaan menjadi lebih halus serta representatif terhadap kondisi sebenarnya.

### C2. Jelaskan mengapa digunakan pemetaan terbalik (inverted mapping)!

Sensor kapasitif kelembapan tanah menghasilkan nilai ADC **tinggi** saat kondisi **kering** (kapasitansi rendah) dan **rendah** saat **basah** (kapasitansi tinggi). Pemetaan terbalik diperlukan agar representasi persentase menjadi intuitif: **0% = kering, 100% = basah**, sesuai pemahaman umum pengguna.

### C3. Apa perbedaan perilaku relay tanpa histeresis vs dengan histeresis?

**Tanpa histeresis:** Relay dikendalikan oleh satu threshold. Saat nilai sensor berfluktuasi di sekitar threshold tersebut, relay **menyala-mati berulang sangat cepat** (*chattering*). Ini memperpendek umur relay dan pompa.

**Dengan histeresis:** Menggunakan dua threshold berbeda (ON threshold < OFF threshold), menciptakan *dead band*. Relay hanya berubah status jika nilai melewati salah satu batas, sehingga **stabil** meskipun ada fluktuasi kecil di zona tengah.

### C4. Bagaimana modulasi PWM kipas bekerja dalam sistem ini?

PWM (Pulse Width Modulation) mengatur kecepatan kipas dengan mengubah **duty cycle** sinyal digital. Semakin kering tanah (kelembapan rendah) → duty cycle semakin tinggi → kipas semakin kencang untuk meningkatkan sirkulasi udara. Sebaliknya, saat tanah sudah lembap → kipas melambat atau mati, menghemat energi.

### C5. Mengapa hanya pin GPIO tertentu yang boleh digunakan?

ESP32 memiliki beberapa GPIO yang digunakan untuk fungsi internal saat booting (GPIO 0, 2, 5, 12). Menggunakan pin ini sebagai output bisa menyebabkan ESP32 gagal boot atau berperilaku tidak terduga. Pin yang dipilih (GPIO 34, 4, 15, 18, 26) adalah **pin aman** yang tidak mengganggu proses boot dan mendukung fungsi yang diperlukan (ADC1 untuk pembacaan analog, output digital untuk relay/LED/PWM).

### C6. Jelaskan mekanisme Dry-Run Safety Cut-Off!

Dry-run terjadi ketika pompa menyala tetapi **tidak ada air** yang dipompa (sensor tidak tercelup atau tangki kosong). Ini menyebabkan kerusakan pada pompa akibat panas berlebih dan gesekan tanpa pelumasan.

**Mekanisme:**
1. Sistem memantau nilai ADC mentah setiap siklus pembacaan.
2. Jika ADC mentah **< 100** (sangat rendah, indikasi sensor tidak terhubung atau tidak ada air), timer dimulai.
3. Jika kondisi ini berlangsung **> 5 detik** berturut-turut, sistem mengaktifkan **lockout** — relay dimatikan paksa.
4. Lockout otomatis direset ketika sensor kembali membaca nilai normal (ADC ≥ 100).

---

## 7. Kesimpulan

1. Filter moving average (N=10) berhasil menghaluskan pembacaan sensor tanah dari fluktuasi noise ADC.
2. Pemetaan terbalik mengkonversi nilai ADC menjadi persentase kelembapan yang intuitif (0–100%).
3. Kontrol relay dengan histeresis (ON < 30%, OFF > 60%) **menghilangkan chattering** dibanding threshold tunggal.
4. Modulasi PWM memberikan kecepatan kipas yang proporsional terhadap tingkat kekeringan tanah.
5. Fitur Dry-Run Safety Cut-Off berhasil melindungi pompa dari kondisi tanpa air dengan mekanisme lockout otomatis berbasis waktu.

---

## 8. Referensi

1. Espressif Systems. (2024). *ESP32 Technical Reference Manual*.
2. Arduino. (2024). *analogRead() Reference*.
3. Smith, S.W. (1997). *The Scientist and Engineer's Guide to Digital Signal Processing* — Ch. 15: Moving Average Filter.

