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
//   - GPIO 3       : JTAG strapping pin (only exception: FAN_PWM_PIN output, PDB gate pull-down)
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
#ifndef SERVO_ACCEL_DEG_S2
#define SERVO_ACCEL_DEG_S2 240.0f // soft start and stop; vision.follow.servo_accel_deg_s2 on the Pi is the same number
#endif
#ifndef SERVO_UPDATE_MS
#define SERVO_UPDATE_MS 10 // twice per servo pulse (50 Hz)
#endif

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

// E-STOP button (J_ESTOP): it opens the shared ENABLE line, so the hardware already cuts the drivers.
// The ESP learns about it by floating GPIO21 for a moment: loop closed = the board's 10k pull-up
// reads HIGH, loop open = LOW. Supervision arms only after a closed loop was seen, so a build
// without the pull-up (or without the button) never trips. Probe cost while driving: < 0.3 ms.
#ifndef ESTOP_LOOP_ENABLED
#define ESTOP_LOOP_ENABLED 1
#endif
#ifndef ESTOP_LOOP_PERIOD_MS
#define ESTOP_LOOP_PERIOD_MS 250
#endif
#ifndef ESTOP_LOOP_CONFIRM
#define ESTOP_LOOP_CONFIRM 2 // consecutive equal probes (the second one follows after 20 ms)
#endif
#ifndef ESTOP_LOOP_RISE_US
#define ESTOP_LOOP_RISE_US 400 // 10k pull-up + 10 nF filter need ~200 us to read HIGH
#endif
// Dead-man for remote driving: "drive" with ttl_ms stops the wheels unless it is repeated in time.
#ifndef DRIVE_TTL_MIN_MS
#define DRIVE_TTL_MIN_MS 100
#endif
#ifndef DRIVE_TTL_MAX_MS
#define DRIVE_TTL_MAX_MS 5000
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
#define HALL_DEBOUNCE_MS 6 // digital (DO) mode software debounce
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
// Board jumpers JP_H0/JP_H1: 1-2 = AO analog (default, HALL_ANALOG_MODE 1, KY-024 49E linear output,
// idle ~1.65 V, 1k/47nF RC); 2-3 = DO digital (LM393 open collector, HALL_ANALOG_MODE 0).
#ifndef HALL_ANALOG_MODE
#define HALL_ANALOG_MODE 1
#endif
// Fixed-rate ADC sampling (esp_timer task). Top wheel speed is ~2.7 rev/s x 4 magnets = ~11 pulses/s,
// so 2 kHz still gives >= 20 samples per magnet pass while costing only ~8 % of Core 0.
#ifndef HALL_SAMPLE_HZ
#define HALL_SAMPLE_HZ 2000
#endif
#ifndef HALL_ANALOG_TRIGGER
#define HALL_ANALOG_TRIGGER 300 // |ADC - baseline| (12-bit counts) that marks a magnet
#endif
#ifndef HALL_ANALOG_RELEASE
#define HALL_ANALOG_RELEASE 150 // ... and back below this before the next magnet can count
#endif
#ifndef HALL_ANALOG_CONFIRM
#define HALL_ANALOG_CONFIRM 2 // consecutive samples per transition (spike rejection)
#endif
#ifndef HALL_ANALOG_POLARITY
#define HALL_ANALOG_POLARITY 0 // 0 = either pole, +1 = only above baseline, -1 = only below
#endif
#ifndef HALL_BASELINE_SAMPLES
#define HALL_BASELINE_SAMPLES 31 // boot median per sensor
#endif
#ifndef HALL_BASELINE_NOMINAL
#define HALL_BASELINE_NOMINAL 2150 // ~1.65 V at the default 12 dB attenuation
#endif
#ifndef HALL_BASELINE_MAX_DEV
#define HALL_BASELINE_MAX_DEV 500 // boot median further off = magnet in front / no sensor: use nominal
#endif
#ifndef HALL_RATE_TIMEOUT_MS
#define HALL_RATE_TIMEOUT_MS 1000 // no pulse for this long = wheel stopped (PID speed estimate)
#endif
#ifndef HALL_BASELINE_TRACK_SHIFT
#define HALL_BASELINE_TRACK_SHIFT 12 // idle drift tracking, tau = 2^12 samples (~2 s at 2 kHz)
#endif
#if HALL_ANALOG_TRIGGER <= HALL_ANALOG_RELEASE || HALL_ANALOG_RELEASE <= 0
#error "Hall hysteresis needs HALL_ANALOG_TRIGGER > HALL_ANALOG_RELEASE > 0"
#endif
#if HALL_SAMPLE_HZ < 500 || HALL_SAMPLE_HZ > 20000
#error "HALL_SAMPLE_HZ must stay in 500..20000"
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
#ifndef AVOID_CONFIRM_HITS
#define AVOID_CONFIRM_HITS 3 // consecutive echoes below AVOID_DISTANCE_CM before reacting
#endif
#ifndef AVOID_MAX_REVERSE_MS
#define AVOID_MAX_REVERSE_MS 800 // reverse at most this long, then stop (drive 0)
#endif
#ifndef AVOID_CLEAR_CM
#define AVOID_CLEAR_CM 35.0f // obstacle counts as gone above this (hysteresis)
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
// ROM-pinned labels "ROMHEX=label;ROMHEX=label" (every probe's ROM is logged at boot as ds18_probe).
// Labelled probes take slots from the top; unlabelled ones keep the positional names above.
// Labels starting with DS18_CONV_PREFIX are the PDB XL4016 heat-sink probes: left out of the body
// temperature, alarm at PDB_CONV_WARN_C instead of DS18_OVERHEAT_C, and drive the fan's converter curve.
// Example: "28FF6A1B33160345=conv_5v;28AA0B1C2D3E4F51=conv_pi"
#ifndef DS18_ROM_LABELS
#define DS18_ROM_LABELS ""
#endif
#ifndef DS18_CONV_PREFIX
#define DS18_CONV_PREFIX "conv"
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
#ifndef RFID_POLL_MS
#define RFID_POLL_MS 200 // <= 5 Hz, and never while driving (MFRC522 blocks ~25-36 ms per poll)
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
#ifndef LCD_CHARS_PER_SERVICE
#define LCD_CHARS_PER_SERVICE 6 // LCD cells written per control-loop pass (~1.5 ms each over the PCF backpack)
#endif

// =====================
// Power board (PDB Rev2) I2C devices on the shared bus.
// The PCF8574P switches motor power (P0, raw input), Pi 5.1V (P1) and the Pi watchdog (P4):
// the LCD auto-detect must never write HD44780 init bytes to it.
// =====================
#ifndef PDB_PCF8574_ADDR
#define PDB_PCF8574_ADDR 0x20
#endif
#ifndef PDB_ADS1115_ADDR
#define PDB_ADS1115_ADDR 0x48
#endif
#ifndef PDB_OLED_ADDR
#define PDB_OLED_ADDR 0x3C // 0.96" SSD1306 on the PDB (J_OLED_PDB, 3.3 V)
#endif
#if LCD_I2C_ADDR == PDB_PCF8574_ADDR
#error "LCD_I2C_ADDR collides with the power board PCF8574 (PDB_PCF8574_ADDR)"
#endif

// =====================
// Power telemetry, source detection & battery policy (PDB on GPIO8/9)
// Input 9-25.2 V: HP 19.5 V adapter, 12 V battery or 3S-6S Li-ion + BMS (one source at a time).
// PDB Rev 2.4: no 12 V rail; the motor rail (VMOT / MOTOR VIN) is the switched input voltage.
// =====================
#ifndef PDB_POWER_ENABLED
#define PDB_POWER_ENABLED 1
#endif
#ifndef PDB_OLED_ENABLED
#define PDB_OLED_ENABLED 1
#endif

// PCF8574P outputs. P0/P1 are active-high (2.2k pull-ups: rails are ON at power-up);
// P4 is an active-low pulse into the Pi 5 J2 power button (PC817 opto).
#define PDB_PCF_BIT_MOTOR  0 // VMOT / MOTOR VIN: A4988 VMOT + "VIN EK" + on-board 6 V servo XL4015 (MOD_SERVO)
#define PDB_PCF_BIT_PI     1 // Pi 5.1 V converter
#define PDB_PCF_BIT_PI_BTN 4 // Pi 5 power button (watchdog / clean-shutdown request)
// PCF8574 inputs (2.2k/3.3k dividers, 1 = rail present). Their latch bits are always written high.
// PDB Rev 2.5 map: P0 motor, P1 Pi, P2 NC, P3 Pi sense, P4 Pi button, P5/P6 NC, P7 head sense.
#define PDB_PCF_BIT_SENSE_MOTOR 2 // VMOT after F_12V + ACS712 (PDB Rev 2.7, pin 6)
#define PDB_PCF_BIT_SENSE_HEAD  7 // 5V_HEAD after F_HEAD (pin 12)
#define PDB_PCF_BIT_SENSE_PI    3 // 5V1_PI after F_PI (pin 7)
#define PDB_PCF_OUT_MASK ((1u << PDB_PCF_BIT_MOTOR) | (1u << PDB_PCF_BIT_PI) | (1u << PDB_PCF_BIT_PI_BTN))
#if ((1u << PDB_PCF_BIT_SENSE_MOTOR) | (1u << PDB_PCF_BIT_SENSE_HEAD) | (1u << PDB_PCF_BIT_SENSE_PI)) & PDB_PCF_OUT_MASK
#error "PCF8574 sense inputs overlap an output bit"
#endif

// ADS1115 single-ended channels
#define PDB_ADS_CH_PI    0 // ACS712: Pi 5.1 V rail current
#define PDB_ADS_CH_5V    1 // ACS712: shared 5 V rail current
#define PDB_ADS_CH_MOTOR 2 // ACS712: VMOT rail = steppers + servo XL4015 (MOD_SERVO) + "VIN EK" (at input voltage)
#define PDB_ADS_CH_VBUS  3 // input bus via 100k/12k
#ifndef PDB_ADS_PGA_BITS
#define PDB_ADS_PGA_BITS 1 // 1 = +/-4.096 V full scale (bus divider tops out at 2.7 V)
#endif
#ifndef PDB_ADS_FSR_MV
#define PDB_ADS_FSR_MV 4096.0f
#endif
#ifndef PDB_ADS_DR_BITS
#define PDB_ADS_DR_BITS 4 // 4 = 128 SPS (7.8 ms per single-shot conversion)
#endif
#ifndef PDB_ADS_CONV_MS
#define PDB_ADS_CONV_MS 11 // 7.8 ms nominal at 128 SPS + oscillator tolerance; stamped AFTER the start write
#endif

// ACS712 modules (5 V supply) through a 10k/10k divider: I = (2*Vadc - zero) / sensitivity
// ACS712 is ratiometric: zero = Vcc/2 and sensitivity scales with Vcc. The PDB feeds it 5.20 V.
#ifndef PDB_ACS712_SUPPLY_V
#define PDB_ACS712_SUPPLY_V 5.20f
#endif
#ifndef PDB_ACS712_MV_PER_A_5V
#define PDB_ACS712_MV_PER_A_5V 66.0f // datasheet at 5.00 V: 30 A = 66, 20 A = 100, 5 A = 185 mV/A
#endif
#define PDB_ACS712_MV_PER_A (PDB_ACS712_MV_PER_A_5V * PDB_ACS712_SUPPLY_V / 5.0f) // 68.6 mV/A at 5.20 V
#define PDB_ACS712_ZERO_MV (PDB_ACS712_SUPPLY_V * 500.0f)                         // 2600 mV at 5.20 V
#ifndef PDB_ACS712_DIVIDER
#define PDB_ACS712_DIVIDER 2.0f
#endif
#ifndef PDB_ACS_DEADBAND_A
#define PDB_ACS_DEADBAND_A 0.04f
#endif
#ifndef PDB_VBUS_DIVIDER
#define PDB_VBUS_DIVIDER ((100.0f + 12.0f) / 12.0f)
#endif
#ifndef PDB_VBUS_MIN_VALID_V
#define PDB_VBUS_MIN_VALID_V 6.0f // below this the reading is treated as "no input / ADC fault"
#endif

// Input power model: motor rail is at input voltage; 5 V rails pass through bucks.
#ifndef PDB_PI_RAIL_V
#define PDB_PI_RAIL_V 5.10f
#endif
#ifndef PDB_5V_RAIL_V
#define PDB_5V_RAIL_V 5.00f
#endif
#ifndef PDB_BUCK_EFFICIENCY
#define PDB_BUCK_EFFICIENCY 0.88f
#endif
#ifndef PDB_UNMEASURED_LOAD_W
#define PDB_UNMEASURED_LOAD_W 0.0f
#endif
#ifndef PDB_FILTER_TAU_MS
#define PDB_FILTER_TAU_MS 600 // EMA time constant for V/I readings
#endif

// Zero-current calibration (loads off). The motor rail is cut briefly at every boot. The Pi rail is
// never cut for it (PCF outputs come up high, so the Pi is already running when the ESP boots): its
// zero is learned whenever the rail is off anyway (warm reset with P1 off, power_pi_off, battery
// policy) and every switched rail is re-zeroed after PDB_IDLE_ZERO_AFTER_MS off. Zeros persist in NVS.
#ifndef PDB_ZERO_CAL_SAMPLES
#define PDB_ZERO_CAL_SAMPLES 24
#endif
#ifndef PDB_RAIL_SETTLE_MS
#define PDB_RAIL_SETTLE_MS 450 // Rev 2.7 soft-start switches need ~200 ms to turn off
#endif
#ifndef PDB_BOOT_ZERO_MOTOR
#define PDB_BOOT_ZERO_MOTOR 1
#endif
#ifndef PDB_BOOT_ZERO_PI_ON_POWERON
#define PDB_BOOT_ZERO_PI_ON_POWERON 0 // 1 browns the Pi out at every cold boot
#endif
#ifndef PDB_IDLE_ZERO_AFTER_MS
#define PDB_IDLE_ZERO_AFTER_MS 3000
#endif
#ifndef PDB_ZERO_MAX_DEV_MV
#define PDB_ZERO_MAX_DEV_MV 250.0f // reject a motor zero this far from nominal (load was on)
#endif
// Pi / 5 V zeros are stored as offsets from the motor zero (same 5.20 V supply), so every fresh
// motor zero (boot, motor rail idle) also corrects them for supply drift (common mode).
#ifndef PDB_ZERO_MAX_OFFSET_MV
#define PDB_ZERO_MAX_OFFSET_MV 100.0f
#endif

// Source detection
#define PDB_SRC_AUTO    0
#define PDB_SRC_ADAPTER 1
#define PDB_SRC_BATTERY 2
#ifndef PDB_SOURCE_FORCE
#define PDB_SOURCE_FORCE PDB_SRC_AUTO
#endif
#ifndef PDB_ADAPTER_V_MIN
#define PDB_ADAPTER_V_MIN 19.0f // HP 19.5 V window (load-compensated)
#endif
#ifndef PDB_ADAPTER_V_MAX
#define PDB_ADAPTER_V_MAX 20.0f
#endif
#ifndef PDB_ADAPTER_W
#define PDB_ADAPTER_W 200
#endif
#ifndef PDB_SRC_SETTLE_MS
#define PDB_SRC_SETTLE_MS 3000
#endif
#ifndef PDB_SRC_R_ADAPTER_MAX_OHM
#define PDB_SRC_R_ADAPTER_MAX_OHM 0.06f // cable + fuse + reverse FET of a regulated adapter
#endif
#ifndef PDB_SRC_R_BATT_MIN_OHM
#define PDB_SRC_R_BATT_MIN_OHM 0.12f // pack + BMS + wiring sag
#endif
#ifndef PDB_SRC_SAG_MIN_SIGMA_A
#define PDB_SRC_SAG_MIN_SIGMA_A 0.20f // load must swing this much before sag is trusted
#endif
#ifndef PDB_SRC_DECAY_MV_PER_MIN
#define PDB_SRC_DECAY_MV_PER_MIN 3.0f // load-compensated decline that marks a battery
#endif
#ifndef PDB_SRC_SCORE_DECIDE
#define PDB_SRC_SCORE_DECIDE 6
#endif
#ifndef PDB_TREND_SLOTS
#define PDB_TREND_SLOTS 10 // 1 sample per minute -> 10 min decay / SoC trend window
#endif
// HP smart-pin ID (DS2502-like EPROM) on the DS18B20 bus (GPIO41) since PDB Rev 2.4:
// J_DC_IN pin 3 -> 100k pull-down, 1k series, 1N5819 clamp to 3V3 -> J_PWR_TELEM pin 6 -> J_I2C_EXP pin 6.
// A chip found at boot = HP adapter (its memory text is logged); the voltage signature stays the fallback.
#ifndef PDB_HPID_ENABLED
#define PDB_HPID_ENABLED 1
#endif
#ifndef PDB_HPID_FAMILY
#define PDB_HPID_FAMILY 0x09
#endif
#ifndef PDB_HPID_FAMILY_ALT
#define PDB_HPID_FAMILY_ALT 0x89
#endif
#ifndef PDB_HPID_READ_BYTES
#define PDB_HPID_READ_BYTES 128 // DS2502 data memory (one boot-time read, ~70 ms)
#endif

// Battery profile (PDB_BATT_CELLS 0 = no battery configured: only adapter / DC supply)
#define PDB_CHEM_LIION    1
#define PDB_CHEM_LIFEPO4  2
#define PDB_CHEM_LEADACID 3
#ifndef PDB_BATT_CHEMISTRY
#define PDB_BATT_CHEMISTRY PDB_CHEM_LIION
#endif
#ifndef PDB_BATT_CELLS
#define PDB_BATT_CELLS 0 // e.g. 6 = 6S Li-ion, 4 = 4S LiFePO4, 6 = 12 V lead-acid
#endif
#ifndef PDB_BATT_CAPACITY_MAH
#define PDB_BATT_CAPACITY_MAH 0 // 0 = voltage-only SoC (no coulomb counting)
#endif
#ifndef PDB_BATT_R_INT_OHM
#define PDB_BATT_R_INT_OHM 0.10f // sag compensation until the live estimate is valid
#endif
#ifndef PDB_SOC_TAU_MS
#define PDB_SOC_TAU_MS 20000 // smoothing of the voltage-based SoC
#endif
#ifndef PDB_SOC_CC_CORRECT_S
#define PDB_SOC_CC_CORRECT_S 900 // coulomb counter pull toward voltage SoC (under load)
#endif
#ifndef PDB_SOC_CC_REST_CORRECT_S
#define PDB_SOC_CC_REST_CORRECT_S 120 // ... and at rest, where the OCV curve is trustworthy
#endif
#ifndef PDB_SOC_REST_CURRENT_A
#define PDB_SOC_REST_CURRENT_A 0.30f
#endif

// Unknown pack: not the adapter and PDB_BATT_CELLS 0. Loud warning + a conservative voltage cut
// picked from the first rest voltage: <= PDB_GENERIC_12V_CLASS_MAX_V is the 12 V class (lead-acid,
// 3S Li-ion, 4S LiFePO4) cut at lead-acid-safe volts; above it Li-ion, cells = ceil(V / 4.25).
// Set PDB_ASSUME_DC_SUPPLY 1 for a bench/mains DC supply (no warning, no cut).
#ifndef PDB_GENERIC_CUT_ENABLED
#define PDB_GENERIC_CUT_ENABLED 1
#endif
#ifndef PDB_ASSUME_DC_SUPPLY
#define PDB_ASSUME_DC_SUPPLY 0
#endif
#ifndef PDB_GENERIC_12V_CLASS_MAX_V
#define PDB_GENERIC_12V_CLASS_MAX_V 14.6f
#endif
#ifndef PDB_GENERIC_12V_WARN_V
#define PDB_GENERIC_12V_WARN_V 12.2f
#endif
#ifndef PDB_GENERIC_12V_CUT_V
#define PDB_GENERIC_12V_CUT_V 12.0f
#endif
#ifndef PDB_GENERIC_12V_OFF_V
#define PDB_GENERIC_12V_OFF_V 11.8f
#endif
#ifndef PDB_GENERIC_CELL_MAX_V
#define PDB_GENERIC_CELL_MAX_V 4.25f
#endif
#ifndef PDB_GENERIC_CELL_WARN_V
#define PDB_GENERIC_CELL_WARN_V 3.60f
#endif
#ifndef PDB_GENERIC_CELL_CUT_V
#define PDB_GENERIC_CELL_CUT_V 3.50f
#endif
#ifndef PDB_GENERIC_CELL_OFF_V
#define PDB_GENERIC_CELL_OFF_V 3.40f
#endif
#ifndef PDB_PROFILE_WARN_PERIOD_MS
#define PDB_PROFILE_WARN_PERIOD_MS 600000UL // repeat the "no battery profile" warning
#endif
// Lead-acid policy in rest volts per cell (12 V pack: warn 12.2, motor cut 12.0, Pi off 11.8 V).
#ifndef PDB_LEADACID_WARN_V_CELL
#define PDB_LEADACID_WARN_V_CELL 2.033f
#endif
#ifndef PDB_LEADACID_CUT_V_CELL
#define PDB_LEADACID_CUT_V_CELL 2.000f
#endif
#ifndef PDB_LEADACID_OFF_V_CELL
#define PDB_LEADACID_OFF_V_CELL 1.967f
#endif
// After the Pi rail is cut: fans off, Wi-Fi off, OLED off, then deep sleep with a periodic check.
#ifndef PDB_LOWPOWER_ENABLED
#define PDB_LOWPOWER_ENABLED 1
#endif
#ifndef PDB_SLEEP_AFTER_MS
#define PDB_SLEEP_AFTER_MS 30000UL
#endif
#ifndef PDB_SLEEP_CHECK_S
#define PDB_SLEEP_CHECK_S 300
#endif
#ifndef PDB_SLEEP_RESUME_MARGIN_V
#define PDB_SLEEP_RESUME_MARGIN_V 1.0f // wake fully only if the input rose this far above the cut
#endif

// Low-battery policy (battery source only; latched until reboot)
#ifndef PDB_SOC_WARN_PCT
#define PDB_SOC_WARN_PCT 15
#endif
#ifndef PDB_SOC_MOTOR_CUT_PCT
#define PDB_SOC_MOTOR_CUT_PCT 10
#endif
#ifndef PDB_SOC_SHUTDOWN_PCT
#define PDB_SOC_SHUTDOWN_PCT 5
#endif
#ifndef PDB_POLICY_DEBOUNCE_MS
#define PDB_POLICY_DEBOUNCE_MS 10000
#endif
#ifndef PDB_PI_SHUTDOWN_GRACE_MS
#define PDB_PI_SHUTDOWN_GRACE_MS 45000 // max wait for the Pi to halt before P1 is cut
#endif
// Pi halt detection is only an optional early cut: PDB_PI_SHUTDOWN_GRACE_MS (timer) is the primary
// path. A halted Pi 5 (POWER_OFF_ON_HALT=0) still draws ~0.25 A, inside the ACS712-30A offset/noise
// (~+/-0.3 A), so when enabled it needs an 8 s average that dropped by PDB_PI_HALT_DROP_A since the
// shutdown request (offset cancels) AND sits below PDB_PI_HALT_CURRENT_A.
#ifndef PDB_PI_HALT_DETECT
#define PDB_PI_HALT_DETECT 0
#endif
#ifndef PDB_PI_HALT_AVG_MS
#define PDB_PI_HALT_AVG_MS 8000
#endif
#ifndef PDB_PI_HALT_DROP_A
#define PDB_PI_HALT_DROP_A 0.30f
#endif
#ifndef PDB_PI_HALT_CURRENT_A
#define PDB_PI_HALT_CURRENT_A 0.45f
#endif
#ifndef PDB_PI_HALT_CONFIRM_MS
#define PDB_PI_HALT_CONFIRM_MS 5000
#endif
#ifndef PDB_PI_HALT_MIN_WAIT_MS
#define PDB_PI_HALT_MIN_WAIT_MS 15000 // never trust "halted" before the Pi had time to shut down
#endif
#ifndef PDB_PI_BUTTON_PULSE_MS
#define PDB_PI_BUTTON_PULSE_MS 250
#endif
#ifndef PDB_PI_BUTTON_PULSES
#define PDB_PI_BUTTON_PULSES 1 // Pi OS Lite: 1 press = clean shutdown (desktop needs 2)
#endif
// Wake of a halted Pi (power_rail pi on): the head-board opto LED runs from the Pi's own 3V3, so the
// Pi EEPROM must keep POWER_OFF_ON_HALT=0. If neither a host heartbeat nor a current rise of
// PDB_PI_WAKE_RISE_A follows within PDB_PI_WAKE_TIMEOUT_MS, P1 is power-cycled instead.
#ifndef PDB_PI_WAKE_TIMEOUT_MS
#define PDB_PI_WAKE_TIMEOUT_MS 90000
#endif
#ifndef PDB_PI_WAKE_RISE_A
#define PDB_PI_WAKE_RISE_A 0.25f
#endif
#ifndef PDB_PI_CYCLE_OFF_MS
#define PDB_PI_CYCLE_OFF_MS 3000
#endif
#ifndef PDB_PI_HALTED_CUT_MS
#define PDB_PI_HALTED_CUT_MS 3000 // Pi already halted (no heartbeat, low draw): no button press, cut soon
#endif
#ifndef PDB_PI_OFF_MIN_DELAY_MS
#define PDB_PI_OFF_MIN_DELAY_MS 1000
#endif
#ifndef PDB_PI_OFF_MAX_DELAY_MS
#define PDB_PI_OFF_MAX_DELAY_MS 120000
#endif

// Fuse / rail diagnostics (PCF P7 head / P3 Pi polled, motor rail inferred from the A2 current)
#ifndef PDB_SENSE_POLL_MS
#define PDB_SENSE_POLL_MS 500
#endif
#ifndef PDB_SENSE_DEBOUNCE
#define PDB_SENSE_DEBOUNCE 3 // consecutive equal reads
#endif
#ifndef PDB_SENSE_SETTLE_MS
#define PDB_SENSE_SETTLE_MS 2000 // P1 on this long before a missing 5V1_PI means F_PI blew
#endif
#ifndef PDB_MOTOR_DECAY_MS
#define PDB_MOTOR_DECAY_MS 25000 // VMOT bulk caps (~1100 uF) drain only through the motor LED when no driver is fitted: up to ~23 s
#endif
#ifndef PDB_CONV_WARN_C
#define PDB_CONV_WARN_C 80.0f // XL4016 heat-sink alarm (DS18B20 labelled DS18_CONV_PREFIX*)
#endif

// Displays
#ifndef PDB_OLED_REFRESH_MS
#define PDB_OLED_REFRESH_MS 1000
#endif
#ifndef PDB_OLED_CHUNK_BYTES
#define PDB_OLED_CHUNK_BYTES 16 // bytes per I2C write: keeps each bus hold ~2 ms (steppers are polled)
#endif
#ifndef PDB_OLED_CHUNK_GAP_MS
#define PDB_OLED_CHUNK_GAP_MS 4
#endif
#ifndef PDB_OLED_DRIVE_GAP_MS
#define PDB_OLED_DRIVE_GAP_MS 40 // sparser OLED writes while the steppers are driving
#endif

#if PDB_SOC_WARN_PCT <= PDB_SOC_MOTOR_CUT_PCT || PDB_SOC_MOTOR_CUT_PCT <= PDB_SOC_SHUTDOWN_PCT
#error "Low-battery thresholds must satisfy WARN > MOTOR_CUT > SHUTDOWN"
#endif
#if PDB_OLED_ADDR == LCD_I2C_ADDR || PDB_OLED_ADDR == PDB_PCF8574_ADDR || PDB_OLED_ADDR == PDB_ADS1115_ADDR
#error "PDB_OLED_ADDR collides with another I2C device"
#endif

// =====================
// Body fans: 5 V 2-wire fans on 5V_BODY (always powered since PDB Rev 2.4), low-side IRLZ44N on
// the PDB (10k gate pull-down keeps GPIO3 low at boot). Low PWM frequency on purpose: 2-wire fans
// cannot follow 25 kHz switching.
// =====================
#ifndef FAN_ENABLED
#define FAN_ENABLED 1
#endif
#ifndef FAN_PWM_PIN
#define FAN_PWM_PIN 3 // JTAG strapping pin, only sampled when the STRAP_JTAG eFuse is burned
#endif
#ifndef FAN_PWM_FREQ_HZ
#define FAN_PWM_FREQ_HZ 25
#endif
#ifndef FAN_PWM_RES_BITS
#define FAN_PWM_RES_BITS 13 // low frequency needs >= 12 bits for a valid LEDC divider
#endif
#ifndef FAN_LEDC_CH
#define FAN_LEDC_CH 6 // own LEDC timer (3): buzzers use 0..1, servos 2..5
#endif
#ifndef FAN_ON_MOTOR_RAIL
#define FAN_ON_MOTOR_RAIL 0 // 1 only for PDB <= Rev 2.3, where the fans hung off the switched motor rail
#endif
#ifndef FAN_MIN_DUTY_PCT
#define FAN_MIN_DUTY_PCT 35 // below this 2-wire fans stall
#endif
#ifndef FAN_KICK_MS
#define FAN_KICK_MS 600 // full-duty kick when starting from standstill
#endif
#ifndef FAN_TEMP_ON_C
#define FAN_TEMP_ON_C 35.0f
#endif
#ifndef FAN_TEMP_FULL_C
#define FAN_TEMP_FULL_C 50.0f
#endif
#ifndef FAN_CONV_ON_C
#define FAN_CONV_ON_C 45.0f // converter heat-sink curve (hottest DS18_CONV_PREFIX* probe)
#endif
#ifndef FAN_CONV_FULL_C
#define FAN_CONV_FULL_C 65.0f
#endif
#ifndef FAN_NO_TEMP_DUTY_PCT
#define FAN_NO_TEMP_DUTY_PCT 50 // auto mode without any DS18B20 reading
#endif
#if FAN_PWM_FREQ_HZ < 20 || FAN_PWM_FREQ_HZ > 100
#error "FAN_PWM_FREQ_HZ must stay in 20..100 Hz for 2-wire low-side fans"
#endif

// Boot-time I2C scan: names the known board chips, identifies spare-socket sensors (VL53L0X 0x29,
// BME280/BMP280 0x76/0x77, QMC5883L 0x0D) by an ID register and logs anything unknown.
#ifndef I2C_SCAN_ENABLED
#define I2C_SCAN_ENABLED 1
#endif

#ifndef IR_ENABLED
#define IR_ENABLED 1
#endif
// Defaults of the user settings (app/xSettings.h); the saved value wins once it was changed.
#ifndef MENU_HOME_STYLE
#define MENU_HOME_STYLE 0 // 0 summary, 1 face, 2 clock
#endif
#ifndef MENU_TOAST_S
#define MENU_TOAST_S 4
#endif
#ifndef MENU_KEY_BEEP
#define MENU_KEY_BEEP 1
#endif
#ifndef MENU_DRIVE_SPEED
#define MENU_DRIVE_SPEED 600 // steps/s for the IR drive page and the web drive pad
#endif
#ifndef MENU_DRIVE_TTL_MS
#define MENU_DRIVE_TTL_MS 350 // dead-man of the drive page: IR repeats arrive every ~110 ms
#endif
#ifndef LIVELINESS_DEFAULT
#define LIVELINESS_DEFAULT 1 // 0 off, 1 breathe, 2 micro
#endif
#ifndef FAN_MANUAL_DUTY_PCT
#define FAN_MANUAL_DUTY_PCT 40
#endif
#ifndef BUZZER_FREQ_DEFAULT_HZ
#define BUZZER_FREQ_DEFAULT_HZ 1500
#endif
#ifndef LASER_AUTO_OFF_S
#define LASER_AUTO_OFF_S 30 // 0 = never
#endif
#ifndef NTP_ENABLED
#define NTP_ENABLED 1
#endif
#ifndef NTP_SERVER_1
#define NTP_SERVER_1 "pool.ntp.org"
#endif
#ifndef NTP_SERVER_2
#define NTP_SERVER_2 "time.google.com"
#endif
#ifndef CLOCK_TZ
#define CLOCK_TZ "<+03>-3" // Turkey, no daylight saving
#endif
#ifndef MENU_TURN_RATIO
#define MENU_TURN_RATIO 0.6f // turning in place, relative to the drive speed
#endif
#ifndef MENU_REFRESH_MS
#define MENU_REFRESH_MS 100
#endif
#ifndef MENU_PI_TEXT_MS
#define MENU_PI_TEXT_MS 15000 // text sent by the Pi never stays longer than this
#endif
#ifndef MENU_LEARN_TIMEOUT_MS
#define MENU_LEARN_TIMEOUT_MS 15000
#endif
#ifndef LCD_RESYNC_MS
#define LCD_RESYNC_MS 300000 // re-start the LCD interface at standstill (motor noise can upset it)
#endif
// Event log on the FFat partition (GET /log): two files of this size at most.
#ifndef EVENT_LOG_MAX_BYTES
#define EVENT_LOG_MAX_BYTES 65536
#endif
#define EVENT_LOG_LINE 200  // longest line kept
#define EVENT_LOG_QUEUE 24  // lines waiting for a standstill
#define EVENT_LOG_WRITE_MS 3000
// A firmware installed over Wi-Fi is kept after running this long with the network up; a restart before
// that brings the old one back.
#ifndef OTA_CONFIRM_MS
#define OTA_CONFIRM_MS 30000
#endif
#define SPARE_SENSOR_STEP_MS 60      // one of the three spare sensors per step
#define SPARE_SENSOR_PROBE_MS 30000  // look for newly fitted ones
#define OLED_GRAPHIC_MS 250          // balance horizon and distance graph
#ifndef STATS_SAVE_MS
#define STATS_SAVE_MS 600000
#endif
#ifndef WHEEL_DIAMETER_MM
#define WHEEL_DIAMETER_MM 0 // measure the drive wheel; 0 = show wheel turns instead of metres
#endif
#ifndef SETTINGS_SAVE_DELAY_MS
#define SETTINGS_SAVE_DELAY_MS 2000 // flash is written once, after the last change and never while driving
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

#ifndef IMU_USE_COMPLEMENTARY
#define IMU_USE_COMPLEMENTARY 0 // 1 = gyro + accelerometer blend (check the axis signs on the bench first)
#endif
#ifndef IMU_COMP_ALPHA
#define IMU_COMP_ALPHA 0.98f
#endif
#ifndef IMU_FAIL_LIMIT
#define IMU_FAIL_LIMIT 5 // consecutive failed reads before the attitude counts as lost
#endif
#ifndef IMU_RETRY_MS
#define IMU_RETRY_MS 5000 // re-detect a lost / missing IMU this often (never while driving)
#endif
#ifndef IMU_CAL_SAMPLES
#define IMU_CAL_SAMPLES 40 // averaged into the level offsets
#endif
#ifndef IMU_CAL_MAX_SPREAD_DEG
#define IMU_CAL_MAX_SPREAD_DEG 3.0f // the robot moved during the calibration: reject it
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
// Step generation runs in a hardware-timer ISR (actuators/xStepGen.h); max rate = tick / 2.
#ifndef STEPGEN_TICK_HZ
#define STEPGEN_TICK_HZ 20000
#endif
#ifndef STEPPER_MAX_SPEED
#define STEPPER_MAX_SPEED 2000 // steps/s hard ceiling (stepper_cfg maxSpeed is clamped to it)
#endif
#ifndef STEPPER_ACCEL
#define STEPPER_ACCEL 1000.0f // steps/s^2 for position moves
#endif
#ifndef STEPPER_VEL_ACCEL
#define STEPPER_VEL_ACCEL 3000.0f // steps/s^2 slew limit in velocity mode (drive / PID / skate)
#endif
#ifndef STEPPER_MAX_MOVE_STEPS
#define STEPPER_MAX_MOVE_STEPS 20000L // per relative move / turn command
#endif
#ifndef STEPPER_MAX_POS_STEPS
#define STEPPER_MAX_POS_STEPS 1000000L // absolute position bound
#endif
#if STEPGEN_TICK_HZ < 4000 || STEPGEN_TICK_HZ > 40000
#error "STEPGEN_TICK_HZ must stay in 4000..40000"
#endif
#if (STEPPER_MAX_SPEED * 2) > STEPGEN_TICK_HZ
#error "STEPPER_MAX_SPEED needs STEPGEN_TICK_HZ >= 2x (high + low tick per pulse)"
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
#if FAN_ENABLED && (FAN_LEDC_CH < SERVO_LEDC_CH_BASE + SERVO_COUNT_TOTAL || FAN_LEDC_CH <= BUZZER_LEDC_CH_QUIET || FAN_LEDC_CH > 7)
#error "FAN_LEDC_CH overlaps the buzzer/servo LEDC channels"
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
