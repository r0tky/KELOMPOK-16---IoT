# Lab-1: Sistem Monitoring Kelembapan Tanah — ESP32

Sistem monitoring kelembapan tanah otomatis berbasis ESP32 dengan kontrol pompa air (relay), kipas PWM, sensor suhu DHT22, dan fitur keamanan Dry-Run Safety Cut-Off.

## Komponen & Pin Assignment

| GPIO | Komponen | Fungsi |
|------|----------|--------|
| 34   | Sensor Tanah (ADC1) | Membaca kelembapan tanah |
| 4    | DHT22 | Sensor suhu & kelembapan udara |
| 15   | LED Hijau 🟢 | Indikator tanah lembap (aman) |
| 27   | LED Merah 🔴 | Indikator tanah kering (bahaya) |
| 25   | LED Biru 🔵 | Indikator kipas aktif |
| 18   | PWM Kipas | Modulasi kecepatan kipas |
| 26   | Relay | Kontrol pompa air ON/OFF |
| 33   | Push Button | Toggle mode manual/otomatis |

## Fitur

### 1. Moving Average Filter (N=10)
Merata-ratakan 10 sampel pembacaan ADC terakhir untuk mengurangi noise sensor.

### 2. Pemetaan Terbalik 0–100%
Mengubah nilai ADC (tinggi = kering) menjadi persentase kelembapan yang intuitif (0% = kering, 100% = basah).

### 3. Histeresis Relay (Anti-Chattering)
Relay dikontrol dengan dua threshold untuk mencegah nyala-mati berulang:
- **ON** → kelembapan < 30% (kering)
- **OFF** → kelembapan > 60% (basah)
- **Tidak berubah** → 30%–60% (dead band)

### 4. Modulasi PWM Kipas
Kecepatan kipas menyesuaikan kelembapan tanah + suhu udara:
- Tanah kering & panas → kipas kencang
- Tanah basah (> 80%) → kipas mati

### 5. Dry-Run Safety Cut-Off (C6)
Jika ADC mentah < 100 selama > 5 detik berturut-turut → relay dimatikan paksa (lockout) untuk mencegah kerusakan pompa tanpa air.

### 6. Mode Manual/Otomatis
Tekan push button untuk toggle:
- **Otomatis** — relay dikontrol sensor
- **Manual** — relay tidak berubah otomatis

## Indikator LED

| LED | Kondisi |
|-----|---------|
| 🟢 Hijau ON | Kelembapan ≥ 60% — aman |
| 🔴 Merah ON | Kelembapan < 30% — kering |
| 🟢🔴 Kedip bergantian | 30%–60% — zona transisi |
| 🔵 Biru ON | Kipas aktif |
| 🔵 Biru OFF | Kipas mati (tanah > 80%) |

## Simulasi Wokwi

Proyek ini bisa disimulasikan menggunakan Wokwi VS Code Extension:

1. Buka folder ini di VS Code
2. `Ctrl+Shift+P` → **Wokwi: Start Simulator**
3. Putar potensiometer untuk mengubah kelembapan tanah

## Build & Upload

```bash
# Compile
pio run

# Upload ke ESP32
pio run --target upload

# Monitor serial
pio device monitor
```

## Serial Output (JSON)

```json
{"sen":2048,"moisture":50.0,"temp":25.3,"humi":60.5,"fan_pwm":125,"pump_on":true,"relay_switches":3,"ctrl_mode":"AUTO"}
```

## Struktur File

```
├── src/main.cpp        # Kode utama ESP32
├── platformio.ini      # Konfigurasi PlatformIO + library
├── diagram.json        # Skema rangkaian Wokwi
├── wokwi.toml          # Konfigurasi Wokwi simulator
├── LAPORAN_LAB1.md     # Draf laporan praktikum
└── README.md           # Dokumentasi (file ini)
```
