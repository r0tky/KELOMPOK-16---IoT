# Laporan Praktikum Minggu 1 (Lab-0: Toolchain, Wokwi Simulator, & Git)

- **Mata Kuliah:** Teknologi Internet of Things (IoT) — Prodi S1 Informatika FT UNIB
- **Kelompok:** Kelompok 16 — **FishSlide** (Sistem Penutup Geser Otomatis pada Area Penjemuran Ikan)
- **Kode Lab:** Lab-0 (Orientasi — Sub-CPMK 1.1)

---

## 1. Verifikasi Toolchain, Konfigurasi Proyek, & Kolaborasi Git

| Komponen | Status | Keterangan Verifikasi |
| :--- | :---: | :--- |
| **Toolchain IDE & Ekstensi** | Lulus | VS Code, PlatformIO IDE (`platformio.platformio-ide`), Wokwi Simulator (`wokwi.wokwi-vscode`), Git, dan Python 3.x terpasang. |
| **Kompilasi Firmware** | Lulus | `pio run -d firmware` sukses tanpa error (`firmware.bin` & `firmware.elf` terbentuk). |
| **Konfigurasi Wokwi** | Lulus | [platformio.ini](../firmware/platformio.ini), [wokwi.toml](../wokwi.toml), dan [diagram.json](../diagram.json) (serta di `firmware/`) valid. |
| **Struktur 5 Folder Standar** | Lulus | `firmware/`, `edge-gateway/`, `backend-api/`, `docker/`, `docs/` tersedia beserta `.gitignore`. |
| **Riwayat Commit Anggota** | Lulus | Terverifikasi pada `git log` (`53ab564` Nathan-Algibran, `bbec81f` PIDDYY, `c5c36f4` r0tky). |

---

## 2. Tabel Pengamatan Eksperimen 3 (*Blocking* vs *Non-Blocking*)

> Pengujian mengacu pada logika Eksperimen 3 (`AMBANG_SUHU_C = 32.0`, uji suhu `35.00°C`, dan 5 penekanan cepat tombol darurat `INPUT_PULLUP` pada `GPIO 15`).

| Parameter Uji | Mode *Blocking* (`delay(2000)`) | Mode *Non-Blocking* (`millis()`) | Kesimpulan Teknis |
| :--- | :--- | :--- | :--- |
| **1. Rata-rata Jeda Respons Tombol Darurat (ms)** | ~1000 ms (rentang 0 – 2000 ms tergantung fase `delay(2000)`) | ~1 – 50 ms (langsung terbaca di iterasi `loop()` berikutnya) | `delay()` menghentikan CPU penuh sehingga input tombol tertunda hingga siklus `delay()` selesai. |
| **2. Keberhasilan Deteksi 5 Tekanan Tombol Cepat** | 0–1 dari 5 tekanan (sebagian besar terlewat saat CPU tertidur) | 5 dari 5 tekanan (100% terdeteksi selama jeda tekan > debounce 50 ms) | Pendekatan `millis()` menjaga polling input tetap responsif tanpa memblokir eksekusi paralel. |
| **3. Contoh Keluaran JSON saat Suhu = 35°C** | `{"device_id":"esp32-unib-node01","seq":12,"uptime_ms":24000,"mode":"blocking","temp_c":35.00,"hum_pct":60.00,"alert":true}` | `{"device_id":"esp32-unib-node01","seq":12,"uptime_ms":24000,"mode":"non-blocking","temp_c":35.00,"hum_pct":60.00,"alert":true}` | Format JSON sama-sama valid karena memakai `ArduinoJson`, namun waktu kirim `non-blocking` konsisten tanpa gangguan tombol. |

*(Lampirkan tangkapan layar Serial Monitor Wokwi saat mengumpulkan ke asisten jika diminta.)*

---

## 3. Jawaban Pertanyaan Analisis (Level C1 – C6)

### 1. [C1 – Mengingat] Fungsi `platformio.ini`, `wokwi.toml`, dan `diagram.json`
- **`platformio.ini`:** Berkas konfigurasi proyek PlatformIO yang menentukan *platform* (`espressif32`), tipe *board* (`esp32doit-devkit-v1`), *framework* (`arduino`), *baud rate* Serial Monitor (`115200`), *build flags*, dan daftar pustaka eksternal (`lib_deps` seperti `ArduinoJson`, `ESP32Servo`, `PubSubClient`, `DHT`).
- **`wokwi.toml`:** Berkas konfigurasi simulator Wokwi yang menunjuk lokasi hasil kompilasi firmware (`.bin` dan `.elf`) dari PlatformIO agar Wokwi dapat menjalankan kode biner tersebut di emulator ESP32.
- **`diagram.json`:** Berkas skema rangkaian virtual berformat JSON yang mendefinisikan daftar komponen (`parts`, seperti ESP32, sensor, LED, resistor, pushbutton) beserta koordinat visual dan jalur kabel koneksi (`connections`) antar-pin.

### 2. [C2 – Memahami] Mengapa `.pio/` dan `.env` Wajib Masuk ke `.gitignore`
- **Direktori `.pio/`:** Berisi artefak kompilasi biner (`.bin`, `.elf`, `.o`, `.a`) dan unduhan *library* (`libdeps/`) yang berukuran besar (puluhan–ratusan MB) serta bergantung pada sistem lokal; semua isi `.pio/` bisa direkonstruksi ulang otomatis lewat `pio run` sehingga tidak boleh memenuhi riwayat Git.
- **Berkas `.env`:** Berisi kredensial sensitif seperti kata sandi Wi-Fi, token API, atau kredensial broker MQTT produksi. Memasukkannya ke `.gitignore` mencegah kebocoran rahasia ke repositori publik GitHub/GitLab.

### 3. [C3 – Menerapkan] Perhitungan Ukuran Payload JSON & Kuota Data Bulanan (30 Hari)
Contoh keluaran 1 baris dari `kirimTelemetriJson()` pada mode `non-blocking` (suhu `35.00°C`, kelembapan `60.00%`):

```json
{"device_id":"esp32-unib-node01","seq":12,"uptime_ms":24000,"mode":"non-blocking","temp_c":35.00,"hum_pct":60.00,"alert":true}
```

- **Ukuran 1 paket JSON:**
  - Tanpa akhiran baris (`\r\n`): **126 byte** *(bervariasi ±1–4 byte tergantung jumlah digit `seq` dan `uptime_ms`)*.
  - Dengan akhiran `Serial.println()` (`\r\n`): **128 byte**.
- **Jumlah pengiriman dalam 30 hari (interval 2 detik):**
  $$N = 30\text{ hari} \times 24\text{ jam} \times 3600\text{ detik} \div 2\text{ detik} = 1.296.000\text{ paket}$$
- **Total kuota data bulanan (level payload aplikasi):**
  - Tanpa `\r\n` ($126\text{ B}$): $1.296.000 \times 126 = 163.296.000\text{ byte} \approx \mathbf{163{,}30\text{ MB}}$ (SI) atau $\mathbf{155{,}73\text{ MiB}}$ (biner).
  - Dengan `\r\n` ($128\text{ B}$): $1.296.000 \times 128 = 165.888.000\text{ byte} \approx \mathbf{165{,}89\text{ MB}}$ (SI) atau $\mathbf{158{,}20\text{ MiB}}$ (biner).

### 4. [C4 – Menganalisis] Mengapa `delay(2000)` Melewatkan Penekanan Tombol Darurat
Fungsi `delay(2000)` bersifat *blocking*: selama 2.000 ms penuh, eksekusi *loop* utama terhenti total pada baris tersebut dan CPU tidak menjalankan baris `digitalRead(PIN_TOMBOL_DARURAT)`. Karena durasi penekanan tombol manusia umumnya hanya ~100–300 ms, seluruh siklus tekan-dan-lepas (*falling* dan *rising edge*) terjadi di tengah jendela buta 2 detik sehingga tidak pernah terbaca oleh mikrokontroler.

### 5. [C5 – Mengevaluasi] `ArduinoJson` (`JsonDocument`) vs `Serial.printf()` Manual
- **Keamanan Memori:** `JsonDocument` (ArduinoJson v7) mengelola alokasi buffer secara terstruktur dan menjaga batas ukuran dokumen sehingga meminimalkan risiko *buffer overflow* atau *stack corruption*, berbeda dengan `sprintf`/`snprintf` manual yang rawan terpotong bila panjang string tidak dihitung cermat.
- **Validitas & Pemeliharaan Kode:** `ArduinoJson` otomatis melakukan *escaping* karakter khusus (`"`, `\`, newline) sehingga keluaran selalu dijamin JSON valid, serta mudah ditambah/ubah field-nya secara deklaratif. Kekurangannya hanya sedikit tambahan overhead RAM/Flash dibanding `Serial.printf()` statis, namun sangat sepadan untuk sistem IoT modern seperti ESP32 (520 KB SRAM).

### 6. [C6 – Mencipta] Modifikasi Toggle Interval `2000 ms` ↔ `500 ms` (Mode Siaga Cepat)
Berikut kode lengkap modifikasi `main.cpp` dengan fitur *toggle* interval telemetri melalui tombol darurat (`GPIO 15`) secara *non-blocking*:

```cpp
#include <Arduino.h>
#include <DHT.h>
#include <ArduinoJson.h>

#define PIN_DHT 4
#define TIPE_DHT DHT22
#define PIN_LED_ALERT 2
#define PIN_TOMBOL_DARURAT 15

const unsigned long INTERVAL_NORMAL_MS = 2000;
const unsigned long INTERVAL_SIAGA_MS  = 500;
const unsigned long DEBOUNCE_MS        = 50;
const float AMBANG_SUHU_C              = 32.0;

DHT dht(PIN_DHT, TIPE_DHT);

unsigned long waktuBacaTerakhir  = 0;
unsigned long waktuTombolTerakhir = 0;
unsigned long intervalTelemetriMs = INTERVAL_NORMAL_MS;
unsigned long nomorPaket         = 0;
bool modeSiagaCepat              = false;
bool statusTombolSebelumnya      = HIGH;

void kirimTelemetriJson(float suhu, float kelembapan, bool alertSuhu) {
  JsonDocument doc;
  doc["device_id"]   = "esp32-unib-node01";
  doc["seq"]         = ++nomorPaket;
  doc["uptime_ms"]   = millis();
  doc["mode"]        = modeSiagaCepat ? "siaga-cepat" : "normal";
  doc["interval_ms"] = intervalTelemetriMs;
  doc["temp_c"]      = serialized(String(suhu, 2));
  doc["hum_pct"]     = serialized(String(kelembapan, 2));
  doc["alert"]       = alertSuhu;

  serializeJson(doc, Serial);
  Serial.println();
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED_ALERT, OUTPUT);
  pinMode(PIN_TOMBOL_DARURAT, INPUT_PULLUP);
  dht.begin();
  Serial.println("{\"event\":\"boot\",\"msg\":\"Simpul IoT UNIB Aktif\"}");
}

void loop() {
  unsigned long sekarang = millis();

  // 1. Toggle mode Normal (2000 ms) <-> Siaga Cepat (500 ms) secara non-blocking
  bool statusTombol = digitalRead(PIN_TOMBOL_DARURAT);
  if (statusTombol == LOW && statusTombolSebelumnya == HIGH &&
      (sekarang - waktuTombolTerakhir >= DEBOUNCE_MS)) {
    waktuTombolTerakhir = sekarang;
    modeSiagaCepat = !modeSiagaCepat;
    intervalTelemetriMs = modeSiagaCepat ? INTERVAL_SIAGA_MS : INTERVAL_NORMAL_MS;
    Serial.printf("{\"event\":\"interval_toggle\",\"mode\":\"%s\",\"interval_ms\":%lu}\n",
                  modeSiagaCepat ? "siaga-cepat" : "normal", intervalTelemetriMs);
  }
  statusTombolSebelumnya = statusTombol;

  // 2. Pembacaan sensor berkala mengikuti interval aktif (2000 ms atau 500 ms)
  if (sekarang - waktuBacaTerakhir >= intervalTelemetriMs) {
    waktuBacaTerakhir = sekarang;
    float h = dht.readHumidity();
    float t = dht.readTemperature();
    if (!isnan(h) && !isnan(t)) {
      bool alert = (t >= AMBANG_SUHU_C);
      digitalWrite(PIN_LED_ALERT, alert ? HIGH : LOW);
      kirimTelemetriJson(t, h, alert);
    }
  }
}
```

*(Catatan: Pada proyek utama Kelompok 16 [firmware/src/main.cpp](../firmware/src/main.cpp), konsep `millis()` non-blocking dan `ArduinoJson` dari Lab-0 ini telah diterapkan penuh untuk seluruh siklus sensor, servo, Wi-Fi, MQTT, dan HTTP.)*

---

## 4. Ceklis Verifikasi Praktikum Minggu 1

| No | Komponen Unjuk Kerja yang Diverifikasi di Laboratorium | Status |
| :---: | :--- | :---: |
| 1 | VS Code, PlatformIO IDE, dan Wokwi Simulator terpasang dan berhasil mengompilasi `firmware.bin` tanpa galat (*zero error*). | [x] Lulus |
| 2 | Simulasi rangkaian di Wokwi berjalan dan menampilkan keluaran JSON valid pada Serial Monitor. | [x] Lulus |
| 3 | Mahasiswa mampu mendemonstrasikan perbedaan respons tombol antara mode *blocking* dan *non-blocking*. | [x] Lulus |
| 4 | Repositori GitHub/GitLab kelompok telah dibuat dengan struktur 5 folder standar dan memiliki riwayat *commit* dari setiap anggota tim. | [x] Lulus |
