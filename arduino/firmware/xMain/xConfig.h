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
#ifndef AVOID_CONTINUOUS_CM
#define AVOID_CONTINUOUS_CM 8.0f
#endif
#ifndef AVOID_REVERSE_SPEED
#define AVOID_REVERSE_SPEED -400.0f
#endif

// =====================
// Dual Laser Pointers (Drive via MOSFET/Transistor stage, Default OFF)
// =====================
#ifndef LASER_ENABLED
#define LASER_ENABLED 1
#endif
#ifndef LASER1_PIN
#define LASER1_PIN 1
#endif
#ifndef LASER2_PIN
#define LASER2_PIN 2
#endif
#ifndef LASER_ACTIVE_HIGH
#define LASER_ACTIVE_HIGH 1
#endif

// =====================
// Dual Buzzers (Independent ESP32-S3 LEDC Hardware PWM Channels)
// =====================
#ifndef BUZZER_ENABLED
#define BUZZER_ENABLED 1
#endif
#ifndef CUTE_BUZZER_LIB_ENABLED
#define CUTE_BUZZER_LIB_ENABLED 0
#endif
#ifndef BUZZER_LOUD_PIN
#define BUZZER_LOUD_PIN 39
#endif
#ifndef BUZZER_QUIET_PIN
#define BUZZER_QUIET_PIN 40
#endif
#ifndef BUZZER_LOUD_ACTIVE
#define BUZZER_LOUD_ACTIVE 0   // 0 = passive piezo (LEDC tone PWM on BZ1)
#endif
#ifndef BUZZER_QUIET_ACTIVE
#define BUZZER_QUIET_ACTIVE 1  // 1 = active DC buzzer (steady HIGH on BZ2 MOSFET)
#endif
#ifndef BUZZER_USE_TONE
#define BUZZER_USE_TONE 1
#endif
#ifndef BUZZER_LEDC_CH_LOUD
#define BUZZER_LEDC_CH_LOUD 0
#endif
#ifndef BUZZER_LEDC_CH_QUIET
#define BUZZER_LEDC_CH_QUIET 1
#endif
#ifndef BUZZER_DISABLE_TONE_WHEN_IR
#define BUZZER_DISABLE_TONE_WHEN_IR 0
#endif
#ifndef BUZZER_REINIT_IR_AFTER_TONE
#define BUZZER_REINIT_IR_AFTER_TONE 0
#endif

// =====================
// DS18B20 1-Wire Temperature Bus (Requires 4.7k pull-up to 3.3V)
// =====================
#ifndef DS18_ENABLED
#define DS18_ENABLED 1
#endif
#ifndef DS18_PIN
#define DS18_PIN 41
#endif
#ifndef DS18_POLL_MS
#define DS18_POLL_MS 5000
#endif
#ifndef DS18_OVERHEAT_C
#define DS18_OVERHEAT_C 60.0f
#endif
// Total expected sensor slots on the 1-Wire bus: body, driver, right1, right2, left1, left2, head, extra
#ifndef DS18_SENSOR_COUNT
#define DS18_SENSOR_COUNT 8
#endif

// =====================
// RFID (MFRC522 over 3.3V Hardware SPI)
// =====================
#ifndef RFID_ENABLED
#define RFID_ENABLED 1
#endif
#ifndef RFID_SS_PIN
#define RFID_SS_PIN 10
#endif
#ifndef RFID_RST_PIN
#define RFID_RST_PIN 14
#endif
#ifndef RFID_REPEAT_MS
#define RFID_REPEAT_MS 2000
#endif

// =====================
// I2C 20x4 LCD & Virtual IR Menu
// =====================
#ifndef LCD_ENABLED
#define LCD_ENABLED 1
#endif
#ifndef LCD_I2C_ADDR
#define LCD_I2C_ADDR 0x3F
#endif
#ifndef LCD_COLS
#define LCD_COLS 20
#endif
#ifndef LCD_ROWS
#define LCD_ROWS 4
#endif
#ifndef LCD_16X1_SPLIT_ROW
#define LCD_16X1_SPLIT_ROW 1
#endif
#ifndef LCD_AUTO_PROMOTE_16X2_IF_SINGLE
#define LCD_AUTO_PROMOTE_16X2_IF_SINGLE 1
#endif

#ifndef IR_ENABLED
#define IR_ENABLED 1
#endif
#ifndef VIRTUAL_MENU_ENABLED
#define VIRTUAL_MENU_ENABLED IR_ENABLED
#endif
#ifndef IR_HW_ENABLED
#define IR_HW_ENABLED 1
#endif
#ifndef IR_PIN
#define IR_PIN 38 // Physical IR receiver OUT (safe GPIO 38; GPIO 48 reserved for NeoPixel)
#endif

// =====================
// Optional EBYTE nRF24 Radio (Disabled; GPIO42/47 reassigned to Direct Pan/Tilt Servos)
// =====================
#ifndef EBYTE_ENABLED
#define EBYTE_ENABLED 0
#endif
#ifndef RADIO_CE_PIN
#define RADIO_CE_PIN 42
#endif
#ifndef RADIO_CSN_PIN
#define RADIO_CSN_PIN 47
#endif
#ifndef RADIO_IRQ_PIN
#define RADIO_IRQ_PIN 38
#endif

#if EBYTE_ENABLED && !SERVO_USE_PCA9685
  #if (PIN_PAN == RADIO_CE_PIN || PIN_PAN == RADIO_CSN_PIN || PIN_TILT == RADIO_CE_PIN || PIN_TILT == RADIO_CSN_PIN)
    #error "EBYTE_ENABLED=1 overlaps direct servo pins GPIO42/47; set SERVO_USE_PCA9685=1 or remap pins"
  #endif
#endif

// =====================
// IMU & Reflex Safety Thresholds
// =====================
#define IMU_I2C_ADDR 0x68
#ifndef IMU_POLL_MS
#define IMU_POLL_MS 20 // 50 Hz fresh IMU sampling when driving in skate or telemetry active
#endif

#ifndef IMPACT_TILT_DELTA_DEG
#define IMPACT_TILT_DELTA_DEG 25.0f
#endif
#ifndef IMPACT_G_FORCE_DELTA
#define IMPACT_G_FORCE_DELTA 4.0f
#endif
#ifndef IMPACT_COOLDOWN_MS
#define IMPACT_COOLDOWN_MS 3000
#endif
#ifndef CLIFF_TILT_DEG
#define CLIFF_TILT_DEG 45.0f
#endif
#ifndef CLIFF_TICKS_REQUIRED
#define CLIFF_TICKS_REQUIRED 2
#endif
#ifndef CLIFF_COOLDOWN_MS
#define CLIFF_COOLDOWN_MS 5000
#endif

// =====================
// Link Safety & Telemetry
// =====================
// Single-board HTTP heartbeat timeout (Pi default heartbeat_ms = 800ms; Wi-Fi Keepalive = 800ms)
#ifndef HEARTBEAT_TIMEOUT_MS
#define HEARTBEAT_TIMEOUT_MS 4500
#endif
#define TELEMETRY_MIN_INTERVAL_MS 20
#ifndef BOOT_CALIBRATION_PROMPT
#define BOOT_CALIBRATION_PROMPT 1
#endif

// =====================
// Stepper Kinematics, Skate Balance PID & Hall Closed-Loop PID
// =====================
#define SKATE_KP  18.0f
#define SKATE_KI  0.0f
#define SKATE_KD  0.8f
#define SKATE_SPEED_LIMIT 2000.0f
#define SKATE_INTEGRAL_LIMIT 20.0f

#ifndef STEPPER_PID_KP
#define STEPPER_PID_KP  1.0f
#endif
#ifndef STEPPER_PID_KI
#define STEPPER_PID_KI  0.0f
#endif
#ifndef STEPPER_PID_KD
#define STEPPER_PID_KD  0.05f
#endif
#ifndef STEPPER_PID_INTERVAL_MS
#define STEPPER_PID_INTERVAL_MS 50
#endif
#ifndef STEPPER_PID_MAX_OUTPUT
#define STEPPER_PID_MAX_OUTPUT SKATE_SPEED_LIMIT
#endif
#ifndef STEPPER_PID_INTEGRAL_LIMIT
#define STEPPER_PID_INTEGRAL_LIMIT 10000.0f
#endif

#ifndef STEPPER_MOTOR_FULLSTEPS
#define STEPPER_MOTOR_FULLSTEPS 200
#endif
#ifndef GEARBOX_RATIO_NUM
#define GEARBOX_RATIO_NUM 38
#endif
#ifndef GEARBOX_RATIO_DEN
#define GEARBOX_RATIO_DEN 14
#endif
#ifndef MICROSTEP
#define MICROSTEP 1
#endif
#ifndef STEPPER_STEPS_PER_REV
#define STEPPER_STEPS_PER_REV ((float)STEPPER_MOTOR_FULLSTEPS * (float)MICROSTEP * (1.0f + ((float)GEARBOX_RATIO_NUM / (float)GEARBOX_RATIO_DEN)))
#endif
#ifndef STEPPER_HOME_TIMEOUT_MS
#define STEPPER_HOME_TIMEOUT_MS 10000UL
#endif

#ifndef STEERING_FORWARD_DEG
#define STEERING_FORWARD_DEG 20.0f
#endif
#ifndef STEERING_INNER_SCALE
#define STEERING_INNER_SCALE 0.6f
#endif

#ifndef STEPPER_STALL_TIMEOUT_MS
#define STEPPER_STALL_TIMEOUT_MS 1000
#endif
#ifndef STEPPER_STALL_MIN_PULSES_PER_INTERVAL
#define STEPPER_STALL_MIN_PULSES_PER_INTERVAL 1
#endif

// =====================
// Servos over I2C (PCA9685)
// =====================
// SERVO_USE_PCA9685 is defined above in Servo System section (default 0: direct GPIO 42/47)
#ifndef PCA9685_ADDR
#define PCA9685_ADDR 0x40
#endif
#ifndef SERVO_FREQ_HZ
#define SERVO_FREQ_HZ 50
#endif
#ifndef SERVO_MIN_US
#define SERVO_MIN_US 500
#endif
#ifndef SERVO_MAX_US
#define SERVO_MAX_US 2500
#endif
#ifndef SERVO_LEDC_CH_BASE
#define SERVO_LEDC_CH_BASE 2 // Channels 0..1 reserved for Buzzers; 2..(2+SERVO_COUNT_TOTAL-1) for direct servos
#endif
#ifndef SERVO_LEDC_RES_BITS
#define SERVO_LEDC_RES_BITS 14 // 16384 ticks @ 50Hz (~1.22 us precision on ESP32-S3)
#endif

// Guard direct-pin servo mode against ESP32-S3 GPIO conflicts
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
  #if (PIN_PAN == I2C_SDA_PIN || PIN_PAN == I2C_SCL_PIN || PIN_TILT == I2C_SDA_PIN || PIN_TILT == I2C_SCL_PIN || \
       PIN_PI_SERVO_1 == I2C_SDA_PIN || PIN_PI_SERVO_1 == I2C_SCL_PIN || PIN_PI_SERVO_2 == I2C_SDA_PIN || PIN_PI_SERVO_2 == I2C_SCL_PIN)
    #error "SERVO_USE_PCA9685=0 servo pin overlaps I2C pins (GPIO8/9); remap servo pins in xConfig.h"
  #endif
  #if (PIN_PAN == ULTRA_ECHO_PIN || PIN_PAN == ULTRA_TRIG_PIN || PIN_TILT == ULTRA_ECHO_PIN || PIN_TILT == ULTRA_TRIG_PIN)
    #error "SERVO_USE_PCA9685=0 servo pin overlaps ultrasonic pins; remap servo pins in xConfig.h"
  #endif
  #if (PIN_PAN == STATUS_NEOPIXEL_PIN || PIN_TILT == STATUS_NEOPIXEL_PIN || PIN_PAN == IR_PIN || PIN_TILT == IR_PIN)
    #error "SERVO_USE_PCA9685=0 servo pin overlaps NeoPixel or IR pin; remap servo pins in xConfig.h"
  #endif
#endif

// Boot / Status timing
#ifndef BOOT_BEEP
#define BOOT_BEEP 0
#endif
#ifndef BOOT_STATUS_ENABLED
#define BOOT_STATUS_ENABLED 1
#endif
#ifndef BOOT_STATUS_STEP_MS
#define BOOT_STATUS_STEP_MS 600
#endif
#ifndef BOOT_UI_ENABLED
#define BOOT_UI_ENABLED 1
#endif
#ifndef BOOT_SPLASH_MS
#define BOOT_SPLASH_MS 400
#endif
#ifndef BOOT_STATUS_OK_MS
#define BOOT_STATUS_OK_MS 220
#endif
#ifndef BOOT_STATUS_FAIL_MS
#define BOOT_STATUS_FAIL_MS 800
#endif

// NVS / Legacy EEPROM fallback offsets (used only on non-ESP32 targets)
#define EEPROM_MAGIC 0x42
#define EEPROM_ADDR_MAGIC   0
#define EEPROM_ADDR_IMU_OFF 1
#define EEPROM_ADDR_BUZZER_FREQ_LOUD 9
#define EEPROM_ADDR_BUZZER_FREQ_QUIET 11
#define EEPROM_ADDR_BUZZER_FREQ_MAGIC 13
#define EEPROM_BUZZER_MAGIC 0xA5
#define EEPROM_ADDR_HALL_MAGIC 100
#define EEPROM_ADDR_HALL_PPR_0 101
#define EEPROM_ADDR_HALL_PPR_1 103
#define EEPROM_HALL_MAGIC 0x5A
#define EEPROM_ADDR_PID_MAGIC 200
#define EEPROM_ADDR_PID_KP_0 201
#define EEPROM_ADDR_PID_KI_0 205
#define EEPROM_ADDR_PID_KD_0 209
#define EEPROM_ADDR_PID_KP_1 213
#define EEPROM_ADDR_PID_KI_1 217
#define EEPROM_ADDR_PID_KD_1 221
#define EEPROM_PID_MAGIC 0xA6

#endif // ROBOT_CONFIG_H
