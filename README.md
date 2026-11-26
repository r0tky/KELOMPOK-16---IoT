# Lab-1: Sistem Monitoring Kelembapan Tanah — ESP32

Kode sumber dan laporan praktikum Lab-1 IoT.

## Pin Assignment

| GPIO | Fungsi |
|------|--------|
| 34   | Sensor tanah (ADC1) |
| 4    | LED Hijau (lembap) |
| 15   | LED Merah (kering) |
| 18   | PWM Kipas |
| 26   | Relay Pompa |

## Fitur

- Moving average filter (window = 10)
- Pemetaan terbalik 0–100%
- Histeresis relay (ON < 30%, OFF > 60%)
- Modulasi PWM kipas
- Dry-Run Safety Cut-Off (C6)

## Build

```bash
pio run
pio run --target upload
pio device monitor
```

