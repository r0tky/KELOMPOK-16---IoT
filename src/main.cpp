
#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_Sensor.h>
#include <Adafruit_BMP280.h>
#include <Adafruit_SSD1306.h>
#include <ArduinoJson.h>
#include <esp_sleep.h>
#include <driver/rtc_io.h>

// =================================================
// MODE PROGRAM
// 1 = SIMULASI WOKWI (tanpa reboot)
// 0 = ESP32 FISIK (deep sleep sungguhan)
// =================================================

#define MODE_SIMULASI_WOKWI 1

// ================= KONFIGURASI =================

#define SDA_PIN 21
#define SCL_PIN 22

#define PIN_LED_STATUS 2
#define PIN_WAKEUP_TOMBOL GPIO_NUM_4

#define LEBAR_LAYAR 128
#define TINGGI_LAYAR 64

#define ALAMAT_OLED 0x3C
#define ALAMAT_BMP 0x76

#define DURASI_TIDUR_DETIK 10

// ================= OBJEK =================

Adafruit_SSD1306 display(
  LEBAR_LAYAR,
  TINGGI_LAYAR,
  &Wire,
  -1
);

Adafruit_BMP280 bmp;

// ================= RTC MEMORY =================

#define RTC_MAGIC 0x1234ABCD

RTC_DATA_ATTR uint32_t rtcMagic = 0;
RTC_DATA_ATTR int nomorSiklusBoot = 0;

RTC_DATA_ATTR float riwayatSuhuTerakhir = 0;
RTC_DATA_ATTR float riwayatTekananTerakhir = 0;

RTC_DATA_ATTR float suhuMaks = -999;
RTC_DATA_ATTR float suhuMin = 999;

// ================= DATA SENSOR =================

struct DataSensor {
  float suhu;
  float tekanan;
  float elevasi;
  bool valid;
};

DataSensor dataCuaca;

esp_sleep_wakeup_cause_t alasanWakeup;

bool oledAktif = false;

// ================= NAMA WAKEUP =================

const char* namaWakeup() {
  switch (alasanWakeup) {
    case ESP_SLEEP_WAKEUP_TIMER:
      return "TIMER";

    case ESP_SLEEP_WAKEUP_EXT0:
      return "EXT0_BUTTON";

    default:
      return "POWER_ON";
  }
}

// ================= I2C SCANNER =================

void pindaiBusI2C() {
  Serial.println("[I2C SCANNER] Memindai perangkat...");

  int jumlah = 0;

  for (byte alamat = 1; alamat < 127; alamat++) {
    Wire.beginTransmission(alamat);

    if (Wire.endTransmission() == 0) {
      Serial.printf(
        "Perangkat ditemukan: 0x%02X\n",
        alamat
      );
      jumlah++;
    }
  }

  Serial.printf(
    "[I2C SCANNER] Total perangkat: %d\n",
    jumlah
  );
}

// ================= DIAGNOSTIK RTC =================

void cetakDiagnostik() {
  Serial.println("\n========================================");

  Serial.printf(
    "[RTC] Siklus Bangun Ke-%d\n",
    nomorSiklusBoot
  );

  Serial.printf(
    "[RTC WAKEUP] Pemicu: %s\n",
    namaWakeup()
  );

  Serial.printf(
    "[RTC MEM] Suhu sebelumnya: %.2f C\n",
    riwayatSuhuTerakhir
  );

  Serial.printf(
    "[RTC MEM] Tekanan sebelumnya: %.2f hPa\n",
    riwayatTekananTerakhir
  );
}

// ================= OLED =================

void tampilkanOLED() {
  if (!oledAktif) return;

  display.clearDisplay();

  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);

  display.setCursor(0, 0);
  display.println("UNIB WEATHER STATION");

  display.drawLine(0, 10, 127, 10, SSD1306_WHITE);

  display.setCursor(0, 14);
  display.printf("Suhu: %.1f C", dataCuaca.suhu);

  display.setCursor(0, 25);
  display.printf("Tekanan: %.1f hPa", dataCuaca.tekanan);

  display.setCursor(0, 36);
  display.printf("Elevasi: %.1f m", dataCuaca.elevasi);

  display.drawLine(0, 48, 127, 48, SSD1306_WHITE);

  display.setCursor(0, 53);
  display.printf(
    "#%d %s",
    nomorSiklusBoot,
    namaWakeup()
  );

  display.display();
}

// ================= JSON =================

void kirimJSON() {
  JsonDocument doc;

  doc["device_id"] = "esp32-weather-st01";
  doc["boot_count"] = nomorSiklusBoot;
  doc["wakeup_cause"] = namaWakeup();

  doc["temp_c"] = dataCuaca.suhu;
  doc["temp_min_c"] = suhuMin;
  doc["temp_max_c"] = suhuMaks;

  doc["pressure_hpa"] = dataCuaca.tekanan;
  doc["altitude_m"] = dataCuaca.elevasi;

  doc["prev_temp_c"] = riwayatSuhuTerakhir;

  serializeJson(doc, Serial);
  Serial.println();
}

// ================= SENSOR =================

void bacaSensor() {
  bool sensorTerdeteksi = bmp.begin(ALAMAT_BMP);

  if (!sensorTerdeteksi) {
    sensorTerdeteksi = bmp.begin(0x77);
  }

  if (sensorTerdeteksi) {
    Serial.println("[BMP280] Sensor terdeteksi.");

    bmp.setSampling(
      Adafruit_BMP280::MODE_FORCED,
      Adafruit_BMP280::SAMPLING_X2,
      Adafruit_BMP280::SAMPLING_X16,
      Adafruit_BMP280::FILTER_X16,
      Adafruit_BMP280::STANDBY_MS_500
    );

    bmp.takeForcedMeasurement();

    dataCuaca.suhu = bmp.readTemperature();

    dataCuaca.tekanan =
      bmp.readPressure() / 100.0F;

    dataCuaca.elevasi =
      bmp.readAltitude(1013.25);

    dataCuaca.valid = true;

  } else {
    Serial.println("[WARNING] BMP280 tidak terdeteksi.");
    Serial.println("[INFO] Menggunakan data simulasi.");

    float variasi =
      (nomorSiklusBoot % 5) * 0.45f;

    dataCuaca.suhu = 27.40f + variasi;

    dataCuaca.tekanan =
      1009.50f - (variasi * 1.2f);

    dataCuaca.elevasi =
      14.2f + (variasi * 0.8f);

    dataCuaca.valid = true;
  }

  if (dataCuaca.suhu > suhuMaks) {
    suhuMaks = dataCuaca.suhu;
  }

  if (dataCuaca.suhu < suhuMin) {
    suhuMin = dataCuaca.suhu;
  }
}

// ================= SATU SIKLUS =================

void jalankanSatuSiklus() {
  nomorSiklusBoot++;

  digitalWrite(PIN_LED_STATUS, HIGH);

  Serial.println("\n\n========================================");
  Serial.println("       ESP32 WEATHER STATION");
  Serial.println("========================================");

  cetakDiagnostik();

  bacaSensor();

  tampilkanOLED();

  kirimJSON();

  if (dataCuaca.valid) {
    riwayatSuhuTerakhir = dataCuaca.suhu;

    riwayatTekananTerakhir =
      dataCuaca.tekanan;
  }

  Serial.println("[STATUS] Pembacaan sensor selesai.");
}

// ================= TAMPILAN TIDUR =================

void tampilkanStatusTidur() {
  if (!oledAktif) return;

  display.clearDisplay();

  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);

  display.setCursor(0, 5);
  display.println("UNIB WEATHER STATION");

  display.drawLine(0, 17, 127, 17, SSD1306_WHITE);

  display.setCursor(0, 25);
  display.println("DEEP SLEEP MODE");

  display.setCursor(0, 40);
  display.println("Menunggu 10 detik...");

  display.display();
}

// ================= SIMULASI WOKWI =================

#if MODE_SIMULASI_WOKWI == 1

void masukDeepSleep() {
  Serial.println("\n[POWER] Persiapan Deep Sleep...");

  Serial.printf(
    "[POWER] Simulasi tidur selama %d detik.\n",
    DURASI_TIDUR_DETIK
  );

  tampilkanStatusTidur();

  digitalWrite(PIN_LED_STATUS, LOW);

  Serial.println("[POWER] LED mati.");
  Serial.println("[POWER] Menunggu timer atau tombol...");

  unsigned long waktuMulai = millis();

  unsigned long durasiTidur =
    DURASI_TIDUR_DETIK * 1000UL;

  bool tombolDitekan = false;

  // Menunggu maksimal 10 detik.
  // Tombol GPIO4 dapat membangunkan lebih awal.

  while (millis() - waktuMulai < durasiTidur) {

    if (digitalRead((int)PIN_WAKEUP_TOMBOL) == LOW) {

      tombolDitekan = true;

      Serial.println("[WAKEUP] Tombol ditekan!");

      // Tunggu tombol dilepas agar tidak langsung
      // terdeteksi sebagai tekanan berulang.

      while (digitalRead((int)PIN_WAKEUP_TOMBOL) == LOW) {
        delay(20);
      }

      break;
    }

    delay(20);
  }

  if (tombolDitekan) {
    alasanWakeup = ESP_SLEEP_WAKEUP_EXT0;

    Serial.println("[WAKEUP] Bangun melalui tombol.");
  } else {
    alasanWakeup = ESP_SLEEP_WAKEUP_TIMER;

    Serial.println("[WAKEUP] Timer 10 detik selesai.");
  }

  Serial.println("[POWER] ESP32 aktif kembali.");

  digitalWrite(PIN_LED_STATUS, HIGH);
}

// ================= DEEP SLEEP ESP32 FISIK =================

#else

void masukDeepSleep() {
  Serial.println("\n[POWER] Persiapan Deep Sleep...");

  // Tunggu tombol dilepas dengan batas waktu.
  unsigned long mulai = millis();

  while (
    digitalRead((int)PIN_WAKEUP_TOMBOL) == LOW &&
    millis() - mulai < 2000
  ) {
    delay(20);
  }

  // Timer wake-up 10 detik
  esp_sleep_enable_timer_wakeup(
    (uint64_t)DURASI_TIDUR_DETIK * 1000000ULL
  );

  // Konfigurasi GPIO4 sebagai RTC input
  rtc_gpio_init(PIN_WAKEUP_TOMBOL);

  rtc_gpio_set_direction(
    PIN_WAKEUP_TOMBOL,
    RTC_GPIO_MODE_INPUT_ONLY
  );

  rtc_gpio_pulldown_dis(PIN_WAKEUP_TOMBOL);
  rtc_gpio_pullup_en(PIN_WAKEUP_TOMBOL);

  // Tombol aktif LOW
  esp_sleep_enable_ext0_wakeup(
    PIN_WAKEUP_TOMBOL,
    0
  );

  digitalWrite(PIN_LED_STATUS, LOW);

  if (oledAktif) {
    display.ssd1306_command(SSD1306_DISPLAYOFF);
  }

  Serial.printf(
    "[POWER] Timer: %d detik\n",
    DURASI_TIDUR_DETIK
  );

  Serial.println("[POWER] EXT0 GPIO4 aktif.");
  Serial.println("[POWER] Memasuki Deep Sleep...");

  Serial.flush();

  delay(50);

  esp_deep_sleep_start();
}

#endif

// ================= SETUP =================

void setup() {
  Serial.begin(115200);

  delay(300);

  pinMode(PIN_LED_STATUS, OUTPUT);
  pinMode(
    (int)PIN_WAKEUP_TOMBOL,
    INPUT_PULLUP
  );

  digitalWrite(PIN_LED_STATUS, HIGH);

  // Ambil penyebab wake-up
  alasanWakeup = esp_sleep_get_wakeup_cause();

  // Inisialisasi RTC
  if (rtcMagic != RTC_MAGIC) {
    rtcMagic = RTC_MAGIC;

    nomorSiklusBoot = 0;

    riwayatSuhuTerakhir = 0;
    riwayatTekananTerakhir = 0;

    suhuMaks = -999;
    suhuMin = 999;
  }

  // I2C
  Wire.begin(SDA_PIN, SCL_PIN);
  Wire.setClock(100000);

  pindaiBusI2C();

  // OLED
  if (!display.begin(
        SSD1306_SWITCHCAPVCC,
        ALAMAT_OLED
      )) {

    Serial.println("[ERROR] OLED gagal diinisialisasi.");

    oledAktif = false;

  } else {
    Serial.println("[OLED] Berhasil diinisialisasi.");

    oledAktif = true;
  }

  jalankanSatuSiklus();

#if MODE_SIMULASI_WOKWI == 0
  masukDeepSleep();
#endif
}

// ================= LOOP =================

void loop() {

#if MODE_SIMULASI_WOKWI == 1

  // Mode simulasi:
  // setiap siklus menunggu 10 detik tanpa reboot.

  masukDeepSleep();

  jalankanSatuSiklus();

#else

  // Mode ESP32 fisik:
  // setup akan dijalankan kembali setelah wake-up.
  delay(1000);

#endif

}
