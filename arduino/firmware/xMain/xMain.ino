#include <Arduino.h>
#if defined(ARDUINO_ARCH_ESP32)
#include <esp_task_wdt.h>
#include <esp_system.h>
#elif defined(ARDUINO_ARCH_AVR)
#include <avr/wdt.h>
#endif

#include "xConfig.h"
#include "xNvsStorage.h"
#include "xProtocol.h"
#include "xRobot.h"
#include "xPeripherals.h"
#include "peripherals/xEbyteRadio.h"
#include "actuators/xNemaController.h"

#include "app/xLcdHub.h"
#include "app/xIrMenuController.h"
#include "app/xCommands.h"
#include "app/xCuteBuzzer.h"

#include "net/xRobotState.h"
#include "net/xWebServer.h"

Robot robot;
OnboardStatusLed g_statusLed;
RobotState g_robotState;
SentryWebServer g_webServer;

unsigned long lastHeartbeatMs = 0;
bool g_linkAlive = false;
bool g_linkEverAlive = false;
bool g_hbTimedOut = false;
bool telemetryOn = false;
unsigned long telemetryInterval = 100;
unsigned long lastTelemetryMs = 0;

static float g_lastPitch = 0, g_lastRoll = 0;
static unsigned long g_lastImpactEvtMs = 0, g_lastCliffEvtMs = 0;
static unsigned long g_lastImuPollMs = 0;
static uint8_t g_cliffTicks = 0;

unsigned long g_lastProxBeepMs = 0;
bool g_proxContinuousOn = false;

#if RFID_ENABLED
RfidReader g_rfid;
String g_lastRfid;
#endif
String g_lastSpeech;
#if LCD_ENABLED
LcdDisplay g_lcd1;
bool g_lcd1Ok = false;
LcdStatus g_lcdStatus;
#endif
#if ULTRA_ENABLED
Ultrasonic g_ultra;
float g_ultraCm = NAN;
bool g_avoidEnable = AVOID_ENABLE_DEFAULT;
#endif
#if LASER_ENABLED
LaserPair g_lasers;
#endif
#if DS18_ENABLED
Ds18b20Manager g_ds18;
#endif
#if BUZZER_ENABLED
BuzzerPair g_buzzer;
BuzzerSongPlayer g_song;
BuzzerOut g_buzzerDefaultOut = BUZZER_OUT_LOUD;
bool g_buzzerBothEnabled = false;
uint16_t g_buzzerFreqLoud = 1500;
uint16_t g_buzzerFreqQuiet = 1200;
#endif
#if IR_HW_ENABLED
IrKeyReader g_irHw;
#endif
#if VIRTUAL_MENU_ENABLED
IrMenuController g_irMenu;
void pushAlert(const String &msg) { g_irMenu.addAlert(msg); }
#else
void pushAlert(const String &) {}
#endif

#if HALL_ENCODER_ENABLED
HallEncoder g_hall0;
HallEncoder g_hall1;
struct HallCalState {
  bool active{false};
  bool updateLcd{false};
  unsigned long startMs{0};
  unsigned long durationMs{5000UL};
  unsigned long lastUiMs{0};
};
static HallCalState g_hallCal;
#endif

static String g_rxLine;
static String g_lcdLineTmp;

static inline void publishEventJson(const String &jsonLine) {
  SERIAL_IO.println(jsonLine);
  g_robotState.recordEvent(jsonLine);
}

static inline void printJsonEscaped(Print &out, const String &s) {
  Protocol::printEscaped(out, s);
}

void triggerSafetyEstop(const __FlashStringHelper *reason) {
  bool wasEstopped = robot.isEstopped();
  robot.estop();
  g_nema.setEnabled(false);
  g_livOn = false;
#if LASER_ENABLED
  g_lasers.off();
#endif
#if ULTRA_ENABLED && BUZZER_ENABLED
  if (g_proxContinuousOn) {
    g_buzzer.stop();
    g_proxContinuousOn = false;
  }
#endif
  if (!wasEstopped) {
    String ev = F("{\"ok\":true,\"event\":\"estop\",\"reason\":\"");
    ev += (reason ? String(reason) : String(F("unknown")));
    ev += F("\"}");
    publishEventJson(ev);
  }
}

void clearSafetyEstop() {
  robot.clearEstop();
  g_nema.setEnabled(true);
  lastHeartbeatMs = millis();
  g_hbTimedOut = false;
}

bool isEncoderCalibrating() {
#if HALL_ENCODER_ENABLED
  return g_hallCal.active;
#else
  return false;
#endif
}

void startEncoderCalibration(unsigned long durMs, bool updateLcd) {
#if HALL_ENCODER_ENABLED
  g_hallCal.durationMs = constrain(durMs, 500UL, 30000UL);
  g_hall0.reset();
  g_hall1.reset();
  g_hallCal.active = true;
  g_hallCal.updateLcd = updateLcd;
  g_hallCal.startMs = millis();
  g_hallCal.lastUiMs = 0;
#if VIRTUAL_MENU_ENABLED && LCD_ENABLED
  if (updateLcd) {
    g_irMenu.lcdPrint(F("CALIBRATE"), F("Rotate wheel..."));
  }
#endif
#else
  (void)durMs; (void)updateLcd;
#endif
}

static inline void tickEncoderCalibration() {
#if HALL_ENCODER_ENABLED
  if (!g_hallCal.active) return;
  unsigned long now = millis();
  unsigned long elapsed = now - g_hallCal.startMs;

#if VIRTUAL_MENU_ENABLED && LCD_ENABLED
  if (g_hallCal.updateLcd && (now - g_hallCal.lastUiMs >= 200UL)) {
    g_hallCal.lastUiMs = now;
    int pct = (int)constrain((elapsed * 100UL) / g_hallCal.durationMs, 0UL, 100UL);
    char topBuf[17];
    char botBuf[21];
    snprintf(topBuf, sizeof(topBuf), "CALIB %d%%", pct);
    snprintf(botBuf, sizeof(botBuf), "p0:%lu p1:%lu", g_hall0.getCount(), g_hall1.getCount());
    g_irMenu.lcdPrint(String(topBuf), String(botBuf));
  }
#endif

  if (elapsed < g_hallCal.durationMs) return;
  g_hallCal.active = false;

  unsigned long c0 = g_hall0.getCount();
  unsigned long c1 = g_hall1.getCount();
  uint16_t v0 = (uint16_t)constrain(c0, 0UL, 65535UL);
  uint16_t v1 = (uint16_t)constrain(c1, 0UL, 65535UL);
  SentryStorage::saveHallPpr(v0, v1);
  if (v0 > 0) g_hall0.setPulsesPerRev(v0);
  if (v1 > 0) g_hall1.setPulsesPerRev(v1);

  float sp0 = (c0 > 0) ? (STEPPER_STEPS_PER_REV / (float)c0) : 0.0f;
  float sp1 = (c1 > 0) ? (STEPPER_STEPS_PER_REV / (float)c1) : 0.0f;
  String ev = F("{\"ok\":true,\"event\":\"encoder_calibrated\",\"p0\":");
  ev += String(c0);
  ev += F(",\"p1\":");
  ev += String(c1);
  ev += F(",\"stepsPerPulse0\":");
  ev += String(sp0, 3);
  ev += F(",\"stepsPerPulse1\":");
  ev += String(sp1, 3);
  ev += '}';
  publishEventJson(ev);

#if VIRTUAL_MENU_ENABLED && LCD_ENABLED
  if (g_hallCal.updateLcd) {
    char doneBuf[21];
    snprintf(doneBuf, sizeof(doneBuf), "p0:%lu p1:%lu", c0, c1);
    g_irMenu.lcdPrint(String(F("CAL DONE")), String(doneBuf));
#if BUZZER_ENABLED
    g_buzzer.beepOn(g_buzzerDefaultOut, g_buzzerFreqLoud, 200);
#endif
  }
#endif
#endif
}

static inline void printTelemetryJson() {
  SERIAL_IO.print(F("{\"ok\":true,\"telemetry\":true,\"estop\":"));
  SERIAL_IO.print(robot.isEstopped() ? F("true") : F("false"));
  SERIAL_IO.print(F(",\"i2c_errors\":"));
  SERIAL_IO.print((unsigned long)Protocol::getI2cErrorCount());
  SERIAL_IO.print(F(",\"pitch\":"));
  SERIAL_IO.print(robot.imu.getPitch(), 2);
  SERIAL_IO.print(F(",\"roll\":"));
  SERIAL_IO.print(robot.imu.getRoll(), 2);
  SERIAL_IO.print(F(",\"pose\":["));
  for (int i = 0; i < SERVO_COUNT_TOTAL; ++i) {
    if (i) SERIAL_IO.print(',');
    SERIAL_IO.print((int)robot.servos.get(i));
  }
  SERIAL_IO.print(F("],\"stepper_pos\":["));
  SERIAL_IO.print(robot.steppers.pos1());
  SERIAL_IO.print(',');
  SERIAL_IO.print(robot.steppers.pos2());
  SERIAL_IO.print(']');
#if RFID_ENABLED
  SERIAL_IO.print(F(",\"rfid\":\""));
  printJsonEscaped(SERIAL_IO, g_lastRfid);
  SERIAL_IO.print('"');
#endif
#if ULTRA_ENABLED
  SERIAL_IO.print(F(",\"ultra_cm\":"));
  if (isnan(g_ultraCm)) SERIAL_IO.print(F("null"));
  else SERIAL_IO.print(g_ultraCm, 1);
#endif
  SERIAL_IO.println('}');
}

static inline void printReflexEvent(const char *name) {
  String ev = F("{\"ok\":true,\"event\":\"");
  ev += name;
  ev += F("\",\"pitch\":");
  ev += String(robot.imu.getPitch(), 1);
  ev += F(",\"roll\":");
  ev += String(robot.imu.getRoll(), 1);
  ev += F(",\"ultra_cm\":");
#if ULTRA_ENABLED
  ev += isnan(g_ultraCm) ? String(F("null")) : String(g_ultraCm, 1);
#else
  ev += String(F("null"));
#endif
  ev += '}';
  publishEventJson(ev);
}

static inline void detectReflexEvents() {
  if (!robot.imu.isReady()) return;
  const float pitch = robot.imu.getPitch();
  const float roll  = robot.imu.getRoll();
  const float accX  = robot.imu.getAccX();
  const float accY  = robot.imu.getAccY();
  const float accZ  = robot.imu.getAccZ();
  const float dTilt = fabs(pitch - g_lastPitch) + fabs(roll - g_lastRoll);
  const float accMag = sqrtf(accX * accX + accY * accY + accZ * accZ);
  const unsigned long now = millis();

  if (now - g_lastImpactEvtMs >= IMPACT_COOLDOWN_MS &&
      (dTilt > IMPACT_TILT_DELTA_DEG || fabs(accMag - 9.81f) > IMPACT_G_FORCE_DELTA)) {
    g_lastImpactEvtMs = now;
    printReflexEvent("impact");
  }

  if (fabs(pitch) > CLIFF_TILT_DEG || fabs(roll) > CLIFF_TILT_DEG) {
    if (g_cliffTicks < CLIFF_TICKS_REQUIRED) g_cliffTicks++;
    if (g_cliffTicks >= CLIFF_TICKS_REQUIRED && now - g_lastCliffEvtMs >= CLIFF_COOLDOWN_MS) {
      g_lastCliffEvtMs = now;
      printReflexEvent("cliff");
    }
  } else {
    g_cliffTicks = 0;
  }

  g_lastPitch = pitch;
  g_lastRoll = roll;
}

static inline void publishStateSnapshot() {
  RobotData snap{};
  snap.pitch = robot.imu.isReady() ? robot.imu.getPitch() : 0.0f;
  snap.roll  = robot.imu.isReady() ? robot.imu.getRoll() : 0.0f;
#if ULTRA_ENABLED
  snap.ultra_cm = g_ultraCm;
  snap.avoid_enable = g_avoidEnable;
#else
  snap.ultra_cm = NAN;
  snap.avoid_enable = false;
#endif
#if RFID_ENABLED
  snap.last_rfid = g_lastRfid;
#endif
  snap.mode = (robot.getMode() == MODE_HEAD_TRACK) ? "stand" : "sit";
  snap.estop = robot.isEstopped();
  snap.hb_timed_out = g_hbTimedOut;
  snap.link_alive = g_linkAlive;
  snap.pca9685_ok = robot.servos.driverOk();
#if SERVO_USE_PCA9685
  static unsigned long s_lastPcaDiagMs = 0;
  static uint8_t s_m1 = 0, s_m2 = 0, s_pre = 0;
  static uint16_t s_panOff = 0;
  if (snap.pca9685_ok && (unsigned long)(millis() - s_lastPcaDiagMs) >= 300UL) {
    s_lastPcaDiagMs = millis();
    robot.servos.getPcaDiag(s_m1, s_m2, s_pre, s_panOff);
  }
  snap.pca_mode1 = s_m1;
  snap.pca_mode2 = s_m2;
  snap.pca_prescale = s_pre;
  snap.pca_pan_off = s_panOff;
#endif
#if DS18_ENABLED
  snap.overheat = g_ds18.hasOverheat();
  for (int i = 0; i < DS18_SENSOR_COUNT; i++) snap.temps[i] = g_ds18.tempC((uint8_t)i);
#endif
  snap.stalled = robot.steppers.anyStalled();
  snap.i2c_errors = Protocol::getI2cErrorCount();
  for (int i = 0; i < SERVO_COUNT_TOTAL; i++) snap.pose[i] = robot.servos.get(i);
  snap.stepper_pos[0] = (int32_t)robot.steppers.pos1();
  snap.stepper_pos[1] = (int32_t)robot.steppers.pos2();
  snap.stepper_speed = robot.steppers.currentSpeed();

  char ledHex[10] = {0};
  g_statusLed.currentHexColor(ledHex, sizeof(ledHex));
  snap.led_state = g_statusLed.stateCode();
  snap.led_label = g_statusLed.stateLabel();
  snap.led_color = ledHex;
  snap.led_pin = g_statusLed.pin();
  snap.led_brightness = g_statusLed.brightness();

#if defined(ARDUINO_ARCH_ESP32)
  snap.free_heap = ESP.getFreeHeap();
  snap.psram_size = ESP.getPsramSize();
  snap.free_psram = ESP.getFreePsram();
  snap.cpu_mhz = ESP.getCpuFreqMHz();
#endif
  g_robotState.publishSnapshot(snap);
}

static inline String espResetReasonName() {
#if defined(ARDUINO_ARCH_ESP32)
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:  return F("power_on");
    case ESP_RST_SW:       return F("software");
    case ESP_RST_PANIC:    return F("panic");
    case ESP_RST_INT_WDT:  return F("int_wdt");
    case ESP_RST_TASK_WDT: return F("task_wdt");
    case ESP_RST_WDT:      return F("wdt");
    case ESP_RST_BROWNOUT: return F("brownout");
    case ESP_RST_USB:      return F("usb");
    default:               return F("other");
  }
#else
  return F("unknown");
#endif
}

static inline void drainIncomingCommands() {
  // 1) Process any queued HTTP /send or /request commands from Core 0
  QueueHandle_t q = g_webServer.cmdQueue();
  if (q) {
    CmdRequestMsg req{};
    while (xQueueReceive(q, &req, 0) == pdTRUE) {
      String cmdStr(req.line);
      if (req.wantReply && req.replyQueue) {
        StringPrint sp(256);
        {
          Protocol::ReplyScope _scope(&sp);
          handleJson(cmdStr);
        }
        CmdReplyMsg reply{};
        String s = sp.str();
        s.trim();
        if (s.length() == 0) s = F("{\"ok\":true}");
        strlcpy(reply.json, s.c_str(), sizeof(reply.json));
        xQueueSend(req.replyQueue, &reply, 0);
      } else {
        StringPrint sink(128);
        Protocol::ReplyScope _scope(&sink);
        handleJson(cmdStr);
      }
    }
  }

  // 2) Process optional USB Type-C Serial NDJSON commands (for local CLI / testing)
  if (Protocol::readLine(SERIAL_IO, g_rxLine)) {
    Protocol::ReplyScope _scope(&SERIAL_IO);
    handleJson(g_rxLine);
  }
}

void stepControlLoopIteration() {
#if VIRTUAL_MENU_ENABLED
  g_irMenu.countLoop();
#endif
  drainIncomingCommands();
  Protocol::pollWireTimeout();

  unsigned long now = millis();
  // Always keep IMU fresh for Web Cockpit / GET /state (50 Hz in Skate/Telemetry, 20 Hz idle)
  unsigned long imuPeriodMs = (telemetryOn || robot.getMode() == MODE_SKATE) ? (unsigned long)IMU_POLL_MS : 50UL;
  if (robot.imu.isReady() && (unsigned long)(now - g_lastImuPollMs) >= imuPeriodMs) {
    g_lastImuPollMs = now;
    robot.imu.read();
  }

  robot.update();

#if IR_HW_ENABLED
  String hwIrKey;
  uint32_t hwIrCode = 0;
  if (g_irHw.poll(hwIrKey, hwIrCode)) {
    char hexBuf[14];
    snprintf(hexBuf, sizeof(hexBuf), "0x%08lX", (unsigned long)hwIrCode);
    String ev = F("{\"ok\":true,\"event\":\"ir_rx\",\"key\":\"");
    ev += hwIrKey;
    ev += F("\",\"code\":\"");
    ev += hexBuf;
    ev += F("\"}");
    publishEventJson(ev);
    if (hwIrKey != F("UNKNOWN")) {
#if VIRTUAL_MENU_ENABLED
      g_irMenu.onKey(hwIrKey, robot);
#endif
    }
  }
#endif

#if RFID_ENABLED
  if (g_rfid.poll()) {
    g_lastRfid = g_rfid.lastUid();
    String ev = F("{\"ok\":true,\"event\":\"rfid\",\"uid\":\"");
    ev += g_lastRfid + F("\"}");
    publishEventJson(ev);
#if LCD_ENABLED
    if (!g_lcdStatus.isPinned()) {
      char tail[9];
      size_t rlen = g_lastRfid.length();
      size_t start = (rlen > 8) ? (rlen - 8) : 0;
      uint8_t ti = 0;
      for (size_t p = start; p < rlen && ti < 8; ++p) tail[ti++] = g_lastRfid[p];
      tail[ti] = '\0';
      g_lcdLineTmp = tail;
      g_lcdStatus.showTo(LCD_TGT_1, "RFID", g_lcdLineTmp);
    }
#endif
  }
#endif

  bool obstacleActive = false;
#if ULTRA_ENABLED
  if (g_ultra.measureIfDue(ULTRA_MEASURE_INTERVAL_MS)) {
    g_ultraCm = g_ultra.lastCm();
  }
  if (!isnan(g_ultraCm) && g_ultraCm > 0 && g_ultraCm < AVOID_DISTANCE_CM) {
    obstacleActive = g_avoidEnable && (robot.getMode() == MODE_SKATE);
    if (obstacleActive && !robot.isEstopped()) {
      robot.setDriveCmd(AVOID_REVERSE_SPEED);
#if LCD_ENABLED
      char cmBuf[12];
      ltoa((long)g_ultraCm, cmBuf, 10);
      g_lcdLineTmp = cmBuf;
      g_lcdLineTmp += "cm";
      g_lcdStatus.show("AVOID", g_lcdLineTmp);
      pushAlert(F("OBSTACLE DETECTED"));
#endif
    }
  }
#if BUZZER_ENABLED
  if (obstacleActive) {
    unsigned long nowp = millis();
    if (g_ultraCm <= AVOID_CONTINUOUS_CM) {
      if (!g_proxContinuousOn) {
        if (g_buzzerBothEnabled) {
          g_buzzer.beepBoth(g_buzzerFreqLoud, 0);
        } else {
          uint16_t f = (g_buzzerDefaultOut == BUZZER_OUT_LOUD) ? g_buzzerFreqLoud : g_buzzerFreqQuiet;
          g_buzzer.beepOn(g_buzzerDefaultOut, f, 0);
        }
        g_proxContinuousOn = true;
      }
    } else {
      unsigned long interval = (unsigned long)((g_ultraCm - AVOID_CONTINUOUS_CM) * 43.5f + 60.0f);
      interval = constrain(interval, 50UL, 1000UL);
      if (nowp - g_lastProxBeepMs >= interval) {
        g_lastProxBeepMs = nowp;
        if (g_buzzerBothEnabled) {
          g_buzzer.beepBoth(g_buzzerFreqLoud, 40);
        } else {
          uint16_t f = (g_buzzerDefaultOut == BUZZER_OUT_LOUD) ? g_buzzerFreqLoud : g_buzzerFreqQuiet;
          g_buzzer.beepOn(g_buzzerDefaultOut, f, 40);
        }
      }
      if (g_proxContinuousOn) {
        g_buzzer.stop();
        g_proxContinuousOn = false;
      }
    }
  } else if (g_proxContinuousOn) {
    g_buzzer.stop();
    g_proxContinuousOn = false;
  }
#endif
#endif

#if VIRTUAL_MENU_ENABLED
  g_irMenu.tick(robot);
#endif
#if LCD_ENABLED
  g_lcdStatus.tick();
#endif
#if BUZZER_ENABLED
  g_song.update();
  g_buzzer.update();
#endif

  // Active link heartbeat safety watchdog (engages once host/UI starts heartbeat)
  if (HEARTBEAT_TIMEOUT_MS > 0 && g_linkEverAlive) {
    bool linkNow = (millis() - lastHeartbeatMs) <= HEARTBEAT_TIMEOUT_MS;
    if (linkNow && !g_linkAlive) {
      g_linkAlive = true;
      g_hbTimedOut = false;
      playCuteSound(CUTE_CONNECTION, true);
    } else if (!linkNow && g_linkAlive) {
      g_linkAlive = false;
      g_hbTimedOut = true;
      playCuteSound(CUTE_DISCONNECTION, true);
    }
    if (!linkNow) {
      g_hbTimedOut = true;
      triggerSafetyEstop(F("hb_timeout"));
    }
  }

#if EBYTE_ENABLED
  g_ebyteRadio.poll();
#endif
  g_nema.update();
#if DS18_ENABLED
  g_ds18.update();
#endif
  tickEncoderCalibration();

  if (telemetryOn && (millis() - lastTelemetryMs >= telemetryInterval)) {
    lastTelemetryMs = millis();
    robot.imu.read();
    printTelemetryJson();
    detectReflexEvents();
  }

  neopixelTick();
  livelinessTick();

  // Update ESP32-S3 onboard GPIO48 status NeoPixel
  bool overheat = false;
#if DS18_ENABLED
  overheat = g_ds18.hasOverheat();
#endif
  bool headBusy = (g_livOn && !robot.isEstopped()) || !robot.servos.isSettled() || ((millis() - g_lastHeadBusyMs) < 1200UL);
  g_statusLed.update(
      overheat,
      robot.isEstopped(),
      g_hbTimedOut,
      robot.steppers.anyStalled(),
      obstacleActive,
      isEncoderCalibrating(),
      g_webServer.isNetworkReady(),
      g_linkAlive,
      robot.isDriving(),
      headBusy);

  static unsigned long s_lastSnapMs = 0;
  if (millis() - s_lastSnapMs >= 50UL) {
    s_lastSnapMs = millis();
    publishStateSnapshot();
  }
}

#if defined(ARDUINO_ARCH_ESP32)
void controlTask(void *pvParameters) {
  (void)pvParameters;
  esp_task_wdt_add(NULL);
  unsigned long lastYieldMs = millis();
  while (true) {
    stepControlLoopIteration();
    esp_task_wdt_reset();

    if (robot.isDriving() || !robot.servos.isSettled()) {
      unsigned long nowMs = millis();
      if (nowMs - lastYieldMs >= 8UL) {
        lastYieldMs = nowMs;
        vTaskDelay(pdMS_TO_TICKS(1));
      } else {
        delayMicroseconds(150);
      }
    } else {
      lastYieldMs = millis();
      vTaskDelay(pdMS_TO_TICKS(2));
    }
  }
}
#endif

void setup() {
  SERIAL_IO.begin(ROBOT_SERIAL_BAUD);
  delay(40);
  SERIAL_IO.println(F("{\"info\":\"boot_start\",\"board\":\"esp32s3-n16r8\"}"));
  SERIAL_IO.flush();

  g_robotState.begin();
  g_statusLed.begin(STATUS_NEOPIXEL_PIN, STATUS_NEOPIXEL_BRIGHTNESS);
  g_statusLed.setState(LED_BOOTING);
  g_statusLed.renderImmediate();

#if defined(ARDUINO_ARCH_ESP32)
  String rstReason = espResetReasonName();
  g_robotState.setResetReason(rstReason);
  if (esp_reset_reason() == ESP_RST_TASK_WDT || esp_reset_reason() == ESP_RST_WDT) {
    SERIAL_IO.println(F("{\"warn\":\"wdt_reset_recovered\"}"));
  }
#endif

  g_rxLine.reserve(256);
  g_lcdLineTmp.reserve(24);
#if RFID_ENABLED
  g_lastRfid.reserve(16);
#endif
  g_lastSpeech.reserve(64);

  Protocol::beginWire();
  robot.begin();
#if SERVO_USE_PCA9685
  bootInfo("pca9685", robot.servos.driverOk());
#else
  bootInfo("servo_direct", robot.servos.driverOk());
#endif

#if HALL_ENCODER_ENABLED
  uint16_t ppr0 = HALL_PULSES_PER_REV_0;
  uint16_t ppr1 = HALL_PULSES_PER_REV_1;
  SentryStorage::loadHallPpr(ppr0, ppr1);
  g_hall0.begin(HALL_PIN_0, ppr0, (bool)HALL_ANALOG_MODE, HALL_ANALOG_THRESHOLD);
  g_hall1.begin(HALL_PIN_1, ppr1, (bool)HALL_ANALOG_MODE, HALL_ANALOG_THRESHOLD);
  robot.steppers.attachHallEncoders(&g_hall0, &g_hall1);

  bool l0 = robot.steppers.loadPidFromEeprom(0);
  bool l1 = robot.steppers.loadPidFromEeprom(1);
  if (l0 || l1) SERIAL_IO.println(F("{\"ok\":true,\"msg\":\"pid_loaded\"}"));
#endif

#if EBYTE_ENABLED && defined(RADIO_CE_PIN) && defined(RADIO_CSN_PIN)
  g_ebyteRadio.begin(RADIO_CE_PIN, RADIO_CSN_PIN, 100);
#endif
  g_nema.begin();

  float imuP = 0.0f, imuR = 0.0f;
  if (SentryStorage::loadImuOffsets(imuP, imuR)) {
    robot.imu.setOffsets(imuP, imuR);
  }
#if BUZZER_ENABLED
  SentryStorage::loadBuzzerFreqs(g_buzzerFreqLoud, g_buzzerFreqQuiet);
#endif

#if LCD_ENABLED
  uint8_t lcd1Addr = LCD_I2C_ADDR;
  bool p1 = i2cDevicePresent(lcd1Addr);
  if (!p1) {
    const uint8_t scanCandidates[] = {0x27, 0x3F, 0x3E, 0x26, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25};
    for (size_t si = 0; si < sizeof(scanCandidates); ++si) {
      if (i2cDevicePresent(scanCandidates[si])) {
        lcd1Addr = scanCandidates[si];
        p1 = true;
        break;
      }
    }
  }
  g_lcd1Ok = p1;
  if (p1) {
    uint8_t rows = LCD_ROWS;
    bool split = (bool)LCD_16X1_SPLIT_ROW;
    if (LCD_AUTO_PROMOTE_16X2_IF_SINGLE && LCD_COLS == 16 && rows == 1) {
      rows = 2;
      split = false;
    }
    g_lcd1.begin(lcd1Addr, LCD_COLS, rows, split);
  }
  g_lcdStatus.begin("", 0);
#if VIRTUAL_MENU_ENABLED
  g_irMenu.reset();
  g_irMenu.showHome();
#endif
  if (BOOT_STATUS_ENABLED && lcdHubAny()) {
    bootUiStep(F("SentryBOT S3"), F("N16R8 BOOT"), BOOT_SPLASH_MS);
    bootInfo("lcd1", g_lcd1Ok);
    bootUiStep(F("LCD1"), g_lcd1Ok ? F("OK") : F("MISSING"), g_lcd1Ok ? BOOT_STATUS_OK_MS : BOOT_STATUS_FAIL_MS);

    bool imuOk = robot.imu.isReady();
    bootInfo("imu", imuOk);
    bootUiStep(F("IMU"), imuOk ? F("OK") : F("MISSING"), imuOk ? BOOT_STATUS_OK_MS : BOOT_STATUS_FAIL_MS);

#if SERVO_USE_PCA9685
    bool pcaOk = i2cDevicePresent(PCA9685_ADDR);
    bootInfo("pca9685", pcaOk);
    bootUiStep(F("SERVO"), pcaOk ? F("PCA9685 OK") : F("PCA MISSING"), pcaOk ? BOOT_STATUS_OK_MS : BOOT_STATUS_FAIL_MS);
#else
    bootInfo("servo_direct", true);
    bootUiStep(F("SERVO"), F("PWM GPIO42/47"), BOOT_STATUS_OK_MS);
#endif
  }
#endif

#if RFID_ENABLED
  g_rfid.begin(RFID_SS_PIN, RFID_RST_PIN);
#endif
#if ULTRA_ENABLED
  g_ultra.begin(ULTRA_TRIG_PIN, ULTRA_ECHO_PIN);
#endif
#if LASER_ENABLED
  g_lasers.begin(LASER1_PIN, LASER2_PIN);
#endif
#if BUZZER_ENABLED
  g_buzzer.begin(BUZZER_LOUD_PIN, BUZZER_QUIET_PIN);
  g_song.begin(&g_buzzer);
  g_song.setDefaultOut(g_buzzerDefaultOut);
  cuteBuzzerInit();
#if BOOT_BEEP
  g_buzzer.beepOn(BUZZER_OUT_LOUD, g_buzzerFreqLoud, 50);
#endif
#endif
#if IR_HW_ENABLED
  g_irHw.begin(IR_PIN);
#endif
#if DS18_ENABLED
  g_ds18.begin(DS18_PIN);
#endif
#if VIRTUAL_MENU_ENABLED && LCD_ENABLED
  g_irMenu.setLcdPrint([](const String &top, const String &bottom) { g_lcdStatus.showTo(LCD_TGT_1, top, bottom, true); });
  g_irMenu.reset();
#endif

  g_statusLed.setState(LED_WIFI_CONNECTING);
  g_statusLed.renderImmediate();
  g_webServer.begin();

#if BOOT_CALIBRATION_PROMPT
  unsigned long t0 = millis();
  SERIAL_IO.println(F("{\"info\":\"press 'c' + Enter in 1s to calibrate\"}"));
  while (millis() - t0 < 1000UL) {
    if (SERIAL_IO.available()) {
      String ln = SERIAL_IO.readStringUntil('\n');
      ln.trim();
      if (ln.equalsIgnoreCase("c") || ln.indexOf("\"cmd\":\"calibrate\"") >= 0) {
        robot.calibrateNeutral();
        SERIAL_IO.println(F("{\"ok\":true,\"msg\":\"boot_calibrated\"}"));
      }
      break;
    }
    delay(5);
  }
#endif

  lastHeartbeatMs = millis();
  publishStateSnapshot();
  SERIAL_IO.println(F("{\"ok\":true,\"msg\":\"ready\",\"board\":\"esp32s3-n16r8\"}"));

#if defined(ARDUINO_ARCH_ESP32)
  #if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
  esp_task_wdt_config_t twdt_config = {
      .timeout_ms = (uint32_t)WDT_TIMEOUT_SEC * 1000U,
      .idle_core_mask = 0,
      .trigger_panic = true
  };
  esp_task_wdt_reconfigure(&twdt_config);
  #else
  esp_task_wdt_init(WDT_TIMEOUT_SEC, true);
  #endif

  xTaskCreatePinnedToCore(
      controlTask,
      "SentryControl",
      12288,
      NULL,
      3,
      NULL,
      1 // Core 1: realtime actuators & sensors; Core 0: Wi-Fi & HTTP dashboard
  );
#endif
}

void loop() {
#if defined(ARDUINO_ARCH_ESP32)
  g_webServer.tick();
  vTaskDelay(pdMS_TO_TICKS(2));
#else
  g_webServer.tick();
  stepControlLoopIteration();
#endif
}
