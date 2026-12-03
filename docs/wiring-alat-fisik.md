# Panduan Wiring & Kalibrasi Alat Fisik FishSlide (Kelompok 16)

Panduan ini menyesuaikan perangkat keras fisik (4 komponen utama: **ESP32 DevKit V1**, **Micro Servo SG90**, **Sensor Hujan 4-pin**, dan **Modul LDR 3-pin**) agar aman sesuai standar kelistrikan ESP32 dan selaras dengan firmware [main.cpp](../firmware/src/main.cpp).

---

## 1. Peringatan Keselamatan Wiring (Perbaikan dari Gambar Referensi)

Jangan menyalin langsung pengabelan pada gambar referensi `Jemuran-Baju-Otomatis-main` karena terdapat tiga risiko perangkat keras:

1. **Tegangan Sensor Wajib `3V3` (Bukan `VIN` 5V):**
   - Pada gambar referensi, `VCC` modul sensor hujan dan LDR disambungkan ke `VIN` (5 V). Pin GPIO ESP32 **tidak toleran 5 V** (maksimum **3,3 V**).
   - **Aturan Wajib:** Hubungkan `VCC` modul sensor hujan dan modul LDR ke pin **`3V3`** ESP32. Hanya **Servo SG90** yang dicatu dari **`VIN` (5 V)** (atau adaptor 5 V eksternal dengan `GND` disatukan).
2. **Jangan Pakai Pin `ADC2` (`D4`) untuk Sensor Analog Saat Wi-Fi Aktif:**
   - Blok `ADC2` (`GPIO 0, 2, 4, 12–15, 25–27`) bentrok dengan radio Wi-Fi pada ESP32. Sensor hujan `AO` dipindahkan ke **`GPIO 34` (`ADC1_CH6`)** yang aman saat Wi-Fi/MQTT berjalan.
3. **Hindari Pin *Strapping Boot* (`D2` / `D15`):**
   - Modul LDR dipindahkan dari `D2`/`D15` ke **`GPIO 35`** (input-only yang aman saat booting maupun Wi-Fi aktif). `GPIO 2` dipakai murni oleh LED *built-in* bawaan board ESP32 sebagai indikator status.

---

## 2. Tabel Pemetaan Pin Fisik Aman

| Komponen Fisik | Pin Modul | Pin ESP32 DevKit V1 | Keterangan |
| :--- | :--- | :--- | :--- |
| **Sensor Hujan (FC-37 / YL-83, 4-pin)** | `VCC` | `3V3` | Wajib 3,3 V |
| | `GND` | `GND` | Ground bersama |
| | `AO` | `D34` (`GPIO 34`) | Input analog `ADC1_CH6` (pin `DO` tidak dipakai) |
| **Modul LDR (3-pin LM393)** | `VCC` | `3V3` | Wajib 3,3 V |
| | `GND` | `GND` | Ground bersama |
| | `DO` | `D35` (`GPIO 35`) | Output digital (`LOW` = terang, `HIGH` = gelap/mendung) |
| **Motor Servo (SG90)** | Kabel Merah (`V+`) | `VIN` | Suplai 5 V |
| | Kabel Cokelat/Hitam (`GND`) | `GND` | Ground bersama |
| | Kabel Oranye/Kuning (`PWM`) | `D18` (`GPIO 18`) | Sinyal PWM 50 Hz |
| **LED Indikator Status** | *(Built-in Board)* | `D2` (`GPIO 2`) | Padam = `OPEN`, Nyala = `CLOSED`, Kedip = `MOVING` |

> **Catatan:** Sambungkan dua kabel dari pelat papan sensor hujan (yang bergaris-garis tembaga) ke dua pin di sisi atas modul pengondisi sinyal LM393 (tidak terbalik polaritas karena hanya pelat resistif).

---

## 3. Diagram Koneksi Breadboard (ASCII)

```text
                    +-------------------------------+
                    |       ESP32 DevKit V1         |
                    |                               |
[Hujan 4-pin]       |                               |
  VCC ------------->| 3V3                           |
  GND ------------->| GND                           |
  AO  ------------->| D34 (ADC1_CH6)                |
                    |                               |
[LDR 3-pin]         |                               |
  VCC ------------->| 3V3 (via rel 3.3V breadboard) |
  GND ------------->| GND (via rel GND breadboard)  |
  DO  ------------->| D35                           |
                    |                               |
[Servo SG90]        |                               |
  Merah (V+) ------>| VIN (5V)                      |
  Cokelat (GND) --->| GND                           |
  Oranye (PWM) ---->| D18                           |
                    |                               |
  (LED Built-in) ---| D2 (otomatis, tanpa kabel)    |
                    +-------------------------------+
```

---

## 4. Cara Build & Upload Firmware (Mode Fisik vs Wokwi)

Konfigurasi di [platformio.ini](../firmware/platformio.ini) menyediakan dua *environment* terpisah dari satu sumber kode [main.cpp](../firmware/src/main.cpp):

1. **Siapkan Wi-Fi (Opsional untuk MQTT/HTTP):**
   Buka [main.cpp](../firmware/src/main.cpp), lalu pada bagian `#if FISHSLIDE_MODE_FISIK == 1` ubah `WIFI_SSID` dan `WIFI_PASS` ke hotspot/router Anda. Jika dibiarkan `GANTI_NAMA_WIFI`, firmware tetap berjalan normal dalam mode *offline* (otomatisasi lokal + kendali Serial Monitor) tanpa error Wi-Fi berulang.
2. **Build & Upload ke ESP32 Fisik:**
   ```powershell
   & "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d firmware -e esp32-fisik -t upload
   ```
3. **Buka Serial Monitor (115200 baud):**
   ```powershell
   & "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" device monitor -d firmware
   ```
4. **Build untuk Simulasi Wokwi (tetap utuh):**
   ```powershell
   & "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d firmware -e esp32doit-devkit-v1
   ```

---

## 5. Panduan Kalibrasi 3 Langkah di Alat Fisik

1. **Kalibrasi Sensor Hujan (`RAIN_MV_KERING` & `RAIN_MV_BASAH`):**
   - Buka Serial Monitor lalu amati payload JSON telemetri field `"rain_mv"` (dalam milivolt terfilter *Moving Average*).
   - Saat pelat sensor **kering**, catat nilai `rain_mv` (umumnya ~2900–3150 mV).
   - Teteskan air ke pelat sensor hingga **basah**, catat nilai `rain_mv` (umumnya ~700–1300 mV).
   - Jika nilai aktual jauh berbeda, perbarui `RAIN_MV_KERING` dan `RAIN_MV_BASAH` di [main.cpp](../firmware/src/main.cpp), lalu *upload* ulang.
2. **Kalibrasi Modul LDR 3-Pin (Trimpot Biru):**
   - Amati nilai `"light_pct"` di Serial Monitor (`100` = terang, `0` = gelap/mendung).
   - Putar perlahan potensiometer/trimpot biru pada PCB modul LDR menggunakan obeng kecil hingga kondisi cahaya normal terbaca `100` dan ketika sensor ditutup tangan berubah menjadi `0`.
   - Jika menginginkan penutup juga **otomatis menutup saat mendung/gelap** (tidak hanya saat hujan), ubah `#define TUTUP_SAAT_GELAP 0` menjadi `1` pada blok `FISHSLIDE_MODE_FISIK == 1` di [main.cpp](../firmware/src/main.cpp).
3. **Kalibrasi Sudut Mekanik & Catu Daya Servo SG90:**
   - Default mode fisik memakai `SERVO_ANGLE_OPEN = 10` dan `SERVO_ANGLE_CLOSED = 100` agar servo tidak mentok ke *hard-stop* `0°`. Sesuaikan angka sudut tersebut dengan arah tarikan rel penutup ikan Anda.
   - **Tips Catu Daya:** Jika ESP32 tiba-tiba *reset* (*brownout*) saat servo mulai bergerak atau beban penutup berat, gunakan adaptor/powerbank 5 V terpisah untuk kabel merah (`V+`) dan cokelat (`GND`) servo SG90, lalu hubungkan kabel `GND` adaptor tersebut ke `GND` ESP32.
