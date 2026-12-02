#ifndef ROBOT_CONFIG_H
#define ROBOT_CONFIG_H
#include <Arduino.h>

// =============================================================================
// SentryBOT Single-Board Configuration (ESP32-S3 WROOM-1 N16R8 - Dual Type-C)
// =============================================================================
// Target MCU: ESP32-S3-N16R8 (16 MB Flash, 8 MB Octal PSRAM, 3.3V Logic)
//
// RESERVED / FORBIDDEN GPIOs ON ESP32-S3-N16R8 (NEVER ASSIGN TO PERIPHERALS):
//   - GPIO 0       : BOOT strapping button
//   - GPIO 3       : JTAG strapping pin
//   - GPIO 19, 20  : USB Type-C #1 (Native USB OTG D- / D+)
//   - GPIO 26..32  : Internal SPI Flash
//   - GPIO 33..37  : Internal Octal PSRAM (crashes N16R8 if touched!)
//   - GPIO 43, 44  : USB Type-C #2 (UART0 U0TXD / U0RXD USB-Serial bridge)
//   - GPIO 45, 46  : Strapping pins (VDD_SPI / boot log)
// =============================================================================

// Optional untracked local configuration (WIFI_SSID, WIFI_PASS, BRIDGE_AUTH_TOKEN)
#if defined(__has_include)
#if __has_include("local_config.h")
#include "local_config.h"
#endif
#endif

#define ROBOT_FW_NAME "xMain"
#define ROBOT_FW_VERSION "2026.11-S3"
#define ROBOT_BOARD_NAME "esp32s3-n16r8"

// Debug / Optional USB NDJSON Serial interface (Type-C UART0 or USB-CDC)
#define ROBOT_SERIAL_BAUD 115200
#ifndef SERIAL_IO
#define SERIAL_IO Serial
#endif

// =====================
// Wi-Fi & HTTP Server (Single-Board Production Control Link)
// =====================
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASS
#define WIFI_PASS ""
#endif
#ifndef WIFI_AP_FALLBACK_ENABLED
#define WIFI_AP_FALLBACK_ENABLED 1
#endif
#ifndef WIFI_AP_SSID
#define WIFI_AP_SSID "SentryBOT-S3"
#endif
#ifndef WIFI_AP_PASS
#define WIFI_AP_PASS ""
#endif

// Optional shared API token protecting POST /send, /request, /led (empty disables auth)
#ifndef BRIDGE_AUTH_TOKEN
#define BRIDGE_AUTH_TOKEN ""
#endif

// mDNS hostname -> accessible as "sentrybot-2.local"
#define MDNS_HOSTNAME "sentrybot-2"
#define HTTP_PORT 8080
#define SERIAL_BUF_SIZE 1024
#define JSON_DOC_SIZE   2048

// FreeRTOS task & watchdog settings
#ifndef WDT_TIMEOUT_SEC
#define WDT_TIMEOUT_SEC 3
#endif
#define CMD_QUEUE_DEPTH 24

// =====================
// Onboard NeoPixel Status Indicator (ESP32-S3-N16R8 GPIO 48)
// =====================
#ifndef STATUS_NEOPIXEL_ENABLED
#define STATUS_NEOPIXEL_ENABLED 1
#endif
#ifndef STATUS_NEOPIXEL_PIN
#define STATUS_NEOPIXEL_PIN 48
#endif
#ifndef STATUS_NEOPIXEL_COUNT
#define STATUS_NEOPIXEL_COUNT 1
#endif
#ifndef STATUS_NEOPIXEL_BRIGHTNESS
#define STATUS_NEOPIXEL_BRIGHTNESS 48 // 0..255 (safe eye comfort indoors)
#endif
#ifndef STATUS_NEOPIXEL_SWAP_RG
#define STATUS_NEOPIXEL_SWAP_RG 0 // Set 1 if RGB channel order on clone is RGB instead of GRB
#endif

// =====================
// I2C Bus (Shared: MPU6050 IMU + PCA9685 Servo + 20x4 LCD via 5V level shifter)
// =====================
#ifndef I2C_SDA_PIN
#define I2C_SDA_PIN 8
#endif
#ifndef I2C_SCL_PIN
#define I2C_SCL_PIN 9
#endif
#ifndef I2C_FREQ_HZ
#define I2C_FREQ_HZ 100000UL
#endif
#ifndef I2C_WIRE_TIMEOUT_MS
#define I2C_WIRE_TIMEOUT_MS 25
#endif

// =====================
// SPI Bus (FSPI Hardware IOMUX: MFRC522 RFID + Optional EBYTE Radio)
// =====================
#ifndef SPI_SCK_PIN
#define SPI_SCK_PIN 12
#endif
#ifndef SPI_MISO_PIN
#define SPI_MISO_PIN 13
#endif
#ifndef SPI_MOSI_PIN
#define SPI_MOSI_PIN 11
#endif

// =====================
// Servo System (Default: Direct ESP32-S3 GPIO 42/47 PWM for Pan/Tilt; optional PCA9685)
// =====================
#ifndef SERVO_USE_PCA9685
#define SERVO_USE_PCA9685 0
#endif

// Keep 4 logical pose indices for Python SERVO_BOUNDS / set_pose compatibility;
// physical channels with pin < 0 (Ear L / Ear R) remain virtual/disabled in direct 2-servo mode.
#define SERVO_COUNT_TOTAL 4

#if !SERVO_USE_PCA9685
// Direct ESP32-S3 GPIO PWM (default: 2 servos via native 14-bit LEDC 50Hz; disables EBYTE 42/47)
#define PIN_PAN        42
#define PIN_TILT       47
#define PIN_PI_SERVO_1 -1
#define PIN_PI_SERVO_2 -1
#else
// When SERVO_USE_PCA9685==1, values below are PCA9685 channels (0..15), NOT ESP32 GPIOs!
#define PIN_PAN        14
#define PIN_TILT       15
#define PIN_PI_SERVO_1 7
#define PIN_PI_SERVO_2 8
#endif

#define PAN_MIN  30
#define PAN_MAX  150
#define TILT_MIN 60
#define TILT_MAX 120
#define SPEED_DEG_PER_S 60

static const uint8_t POSE_STAND[SERVO_COUNT_TOTAL] = {90, 90, 90, 90};

// =====================
// Dual Stepper Motors (STEP/DIR + Shared Active-LOW ENABLE)
// =====================
#ifndef PIN_STEPPER1_STEP
#define PIN_STEPPER1_STEP 15
#endif
#ifndef PIN_STEPPER1_DIR
#define PIN_STEPPER1_DIR  16
#endif
#ifndef PIN_STEPPER2_STEP
#define PIN_STEPPER2_STEP 17
#endif
#ifndef PIN_STEPPER2_DIR
#define PIN_STEPPER2_DIR  18
#endif
#ifndef PIN_STEPPER_ENABLE
#define PIN_STEPPER_ENABLE 21
#endif
#ifndef STEPPER_ENABLE_ACTIVE_LOW
#define STEPPER_ENABLE_ACTIVE_LOW 1
#endif

// Optional limit switches (-1 disabled)
#ifndef PIN_LIMIT1
#define PIN_LIMIT1 -1
#endif
#ifndef PIN_LIMIT2
#define PIN_LIMIT2 -1
#endif
#ifndef LIMIT_ACTIVE_LOW
#define LIMIT_ACTIVE_LOW 1
#endif

// =====================
// Hall Wheel Encoders (ADC1 & Interrupt-capable safe GPIOs 4 & 5)
// =====================
#ifndef HALL_ENCODER_ENABLED
#define HALL_ENCODER_ENABLED 1
#endif
#ifndef HALL_PIN_0
#define HALL_PIN_0 4
#endif
#ifndef HALL_PIN_1
#define HALL_PIN_1 5
#endif
#ifndef HALL_DEBOUNCE_MS
#define HALL_DEBOUNCE_MS 6
#endif
#ifndef HALL_PULSES_PER_REV
#define HALL_PULSES_PER_REV 4
#endif
#ifndef HALL_PULSES_PER_REV_0
#define HALL_PULSES_PER_REV_0 HALL_PULSES_PER_REV
#endif
#ifndef HALL_PULSES_PER_REV_1
#define HALL_PULSES_PER_REV_1 HALL_PULSES_PER_REV
#endif
#ifndef HALL_ANALOG_MODE
#define HALL_ANALOG_MODE 0
#endif
#ifndef HALL_ANALOG_THRESHOLD
#define HALL_ANALOG_THRESHOLD 2048 // 12-bit ADC scale on ESP32-S3 (0..4095)
#endif

// =====================
// HC-SR04 Ultrasonic (ECHO must be 3.3V-safe via voltage divider or 3.3V sensor!)
// =====================
#ifndef ULTRA_ENABLED
#define ULTRA_ENABLED 1
#endif
#ifndef ULTRA_TRIG_PIN
#define ULTRA_TRIG_PIN 6
#endif
#ifndef ULTRA_ECHO_PIN
#define ULTRA_ECHO_PIN 7
#endif
#ifndef ULTRA_MEASURE_INTERVAL_MS
#define ULTRA_MEASURE_INTERVAL_MS 50
#endif
#ifndef ULTRA_PULSE_TIMEOUT_US
#define ULTRA_PULSE_TIMEOUT_US 10000UL
#endif
#ifndef AVOID_ENABLE_DEFAULT
#define AVOID_ENABLE_DEFAULT 1
#endif
#ifndef AVOID_DISTANCE_CM
#define AVOID_DISTANCE_CM 25.0f
#endif

// When closer than this (cm), play a sustained/continuous warning tone
#ifndef AVOID_CONTINUOUS_CM
#define AVOID_CONTINUOUS_CM 8.0f
#endif
#ifndef AVOID_REVERSE_SPEED
// Sit/skate modunda engelden kaçma için geri hız (steps/s)
#define AVOID_REVERSE_SPEED -400.0f
#endif

// Dual laser pointers (cross lasers)
#ifndef LASER_ENABLED
#define LASER_ENABLED 1
#endif
#ifndef LASER1_PIN
#define LASER1_PIN 6
#endif
#ifndef LASER2_PIN
#define LASER2_PIN 7
#endif
#ifndef LASER_ACTIVE_HIGH
#define LASER_ACTIVE_HIGH 1  // 1: HIGH opens laser, 0: LOW opens laser
#endif

// =====================
// Virtual Menu / Physical IR Remote (optional)
// =====================
// Virtual menu controller driven via ESP Web UI / JSON ("ir_key", "menu_goto")
#ifndef IR_ENABLED
#define IR_ENABLED 1
#endif
#ifndef VIRTUAL_MENU_ENABLED
#define VIRTUAL_MENU_ENABLED IR_ENABLED
#endif
// Physical IR receiver hardware (IRremote). Disabled by default when hardware IR is not fitted.
#ifndef IR_HW_ENABLED
#define IR_HW_ENABLED 0
#endif
#ifndef IR_PIN
// IR receiver OUT pin (used only when IR_HW_ENABLED==1)
#define IR_PIN 23
#endif
// =====================
// Dual Buzzer (optional)
// =====================
// Two physical buzzers: one loud, one quiet.
#ifndef BUZZER_ENABLED
#define BUZZER_ENABLED 1
#endif
#ifndef CUTE_BUZZER_LIB_ENABLED
// 1: use CuteBuzzerSounds library if installed, 0: use internal fallback sounds.
#define CUTE_BUZZER_LIB_ENABLED 0
#endif
#ifndef BUZZER_LOUD_PIN
#define BUZZER_LOUD_PIN 2 // Hardware mapping: loud -> pin 2
#endif
#ifndef BUZZER_QUIET_PIN
#define BUZZER_QUIET_PIN 3 // Hardware mapping: quiet -> pin 3
#endif
#ifndef BUZZER_USE_TONE
// 1: use tone() with freq; 0: simple digital on/off
#define BUZZER_USE_TONE 1
#endif

// On AVR, IRremote and tone() can share timers; this may break IR reception after a beep.
// If IR is enabled, prefer disabling `tone()` to avoid timer conflicts that
// occasionally block IR decoding. This setting can be overridden at build-time
// by defining `BUZZER_DISABLE_TONE_WHEN_IR` explicitly.
#ifndef BUZZER_DISABLE_TONE_WHEN_IR
// Physical IR receiver is disabled in this build (web remote is used),
// so keep tone() enabled for proper melody playback.
#define BUZZER_DISABLE_TONE_WHEN_IR 0
#endif

// If tone() is used while physical IR is enabled (BUZZER_DISABLE_TONE_WHEN_IR=0),
// AVR timers can leave IRremote in a stuck state. Re-initialize IR receiver
// shortly after tone() finishes only when physical IR hardware is active.
#ifndef BUZZER_REINIT_IR_AFTER_TONE
#define BUZZER_REINIT_IR_AFTER_TONE 0
#endif

#ifndef BOOT_BEEP
// 1: play short beep on boot
#define BOOT_BEEP 0
#endif

// Boot status screen
#ifndef BOOT_STATUS_ENABLED
#define BOOT_STATUS_ENABLED 1
#endif
#ifndef BOOT_STATUS_STEP_MS
// Increase step time slightly so boot scanning messages are readable on LCD.
#define BOOT_STATUS_STEP_MS 800
#endif

// Boot UI / diagnostics
#ifndef BOOT_UI_ENABLED
#define BOOT_UI_ENABLED 1
#endif
#ifndef BOOT_SPLASH_MS
#define BOOT_SPLASH_MS 450
#endif
#ifndef BOOT_STATUS_OK_MS
#define BOOT_STATUS_OK_MS 250
#endif
#ifndef BOOT_STATUS_FAIL_MS
#define BOOT_STATUS_FAIL_MS 1200
#endif


// =====================
// Servos over I2C (PCA9685)
// =====================
#ifndef SERVO_USE_PCA9685
#define SERVO_USE_PCA9685 1   // 1: use PCA9685 over I2C; 0: use Arduino Servo pins
#endif
#ifndef PCA9685_ADDR
#define PCA9685_ADDR 0x40
#endif
#ifndef SERVO_FREQ_HZ
#define SERVO_FREQ_HZ 50
#endif
// Angle to pulse width mapping (typical analog servo)
#ifndef SERVO_MIN_US
#define SERVO_MIN_US 500
#endif
#ifndef SERVO_MAX_US
#define SERVO_MAX_US 2500
#endif

// Guard direct-pin servo mode against hardware pin collisions (PCA channels 6..9 overlap laser/stepper pins 6..9)
#if !SERVO_USE_PCA9685
  #if defined(PIN_STEPPER_ENABLE) && (PIN_PAN == PIN_STEPPER_ENABLE || PIN_TILT == PIN_STEPPER_ENABLE || PIN_PI_SERVO_1 == PIN_STEPPER_ENABLE || PIN_PI_SERVO_2 == PIN_STEPPER_ENABLE)
    #error "SERVO_USE_PCA9685=0 servo pin overlaps PIN_STEPPER_ENABLE; remap servo pins in xConfig.h"
  #endif
  #if (PIN_PAN == PIN_STEPPER2_STEP || PIN_TILT == PIN_STEPPER2_STEP || PIN_PI_SERVO_1 == PIN_STEPPER2_STEP || PIN_PI_SERVO_2 == PIN_STEPPER2_STEP || \
       PIN_PAN == PIN_STEPPER2_DIR  || PIN_TILT == PIN_STEPPER2_DIR  || PIN_PI_SERVO_1 == PIN_STEPPER2_DIR  || PIN_PI_SERVO_2 == PIN_STEPPER2_DIR  || \
       PIN_PAN == PIN_STEPPER1_STEP || PIN_TILT == PIN_STEPPER1_STEP || PIN_PI_SERVO_1 == PIN_STEPPER1_STEP || PIN_PI_SERVO_2 == PIN_STEPPER1_STEP || \
       PIN_PAN == PIN_STEPPER1_DIR  || PIN_TILT == PIN_STEPPER1_DIR  || PIN_PI_SERVO_1 == PIN_STEPPER1_DIR  || PIN_PI_SERVO_2 == PIN_STEPPER1_DIR)
    #error "SERVO_USE_PCA9685=0 servo pin overlaps stepper pins; remap servo pins in xConfig.h"
  #endif
  #if LASER_ENABLED && (PIN_PAN == LASER1_PIN || PIN_TILT == LASER1_PIN || PIN_PI_SERVO_1 == LASER1_PIN || PIN_PI_SERVO_2 == LASER1_PIN || \
                        PIN_PAN == LASER2_PIN || PIN_TILT == LASER2_PIN || PIN_PI_SERVO_1 == LASER2_PIN || PIN_PI_SERVO_2 == LASER2_PIN)
    #error "SERVO_USE_PCA9685=0 servo pin overlaps laser pins; remap servo pins in xConfig.h"
  #endif
#endif

// NeoPixel (WS2812) removed from this firmware build.

// =====================
// Hall encoder (optional)
// =====================
#ifndef HALL_ENCODER_ENABLED
#define HALL_ENCODER_ENABLED 1
#endif
#ifndef HALL_PIN_0
#define HALL_PIN_0 30
#endif
#ifndef HALL_PIN_1
#define HALL_PIN_1 31
#endif
#ifndef HALL_DEBOUNCE_MS
#define HALL_DEBOUNCE_MS 6
#endif

// Hall sensörleri için manyet/pulse sayısı (varsayılan)
// Varsayılan: tek manyet (1). Eğer her tekerde farklı sayıda manyet varsa
// runtime calibrate ile teker başına çarpanı belirleyebilirsiniz.
// Default pulses-per-rev: set to 4 magnets per wheel
#ifndef HALL_PULSES_PER_REV
#define HALL_PULSES_PER_REV 4
#endif

// Per-teker alternatif makrolar (isteğe bağlı override)
#ifndef HALL_PULSES_PER_REV_0
#define HALL_PULSES_PER_REV_0 HALL_PULSES_PER_REV
#endif
#ifndef HALL_PULSES_PER_REV_1
#define HALL_PULSES_PER_REV_1 HALL_PULSES_PER_REV
#endif

// Analog Hall sensörü kullanımı için ayarlar
#ifndef HALL_ANALOG_MODE
// 0: digitalRead() (Recommended), 1: analogRead() + threshold
#define HALL_ANALOG_MODE 0
#endif
#ifndef HALL_ANALOG_THRESHOLD
// Analog eşik (0..1023). Sensörün çıkışına göre ayarlayın (varsayılan 512).
#define HALL_ANALOG_THRESHOLD 512
#endif

// =====================
// DS18B20 / OneWire temperature sensors
// Single-wire bus: connect all DS18B20 devices to this pin (parasite power NOT required/recommended)
#ifndef DS18_ENABLED
#define DS18_ENABLED 1
#endif
#ifndef DS18_PIN
#define DS18_PIN 24
#endif
#ifndef DS18_POLL_MS
#define DS18_POLL_MS 5000
#endif
// Overheat threshold in Celsius (default)
#ifndef DS18_OVERHEAT_C
#define DS18_OVERHEAT_C 60.0f
#endif
// Expected number of DS18 devices attached (used for reporting). Default 6 as requested.
#ifndef DS18_SENSOR_COUNT
#define DS18_SENSOR_COUNT 8
#endif

#endif // ROBOT_CONFIG_H