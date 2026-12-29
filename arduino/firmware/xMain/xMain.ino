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
#include "actuators/xEstopLoop.h"

#include "app/xLcdHub.h"
#include "app/xPowerManager.h"
#include "app/xSettingsRuntime.h"
#include "app/xMenuBridge.h"
#include "app/xCommands.h"
#include "app/xCuteBuzzer.h"

#include "net/xRobotState.h"
#include "net/xWebServer.h"
#include "app/xOledPages.h"
#include "peripherals/xSpareSensors.h"
#include <esp_ota_ops.h>

Robot robot;
OnboardStatusLed g_statusLed;
RobotState g_robotState;
SentryWebServer g_webServer;
PowerManager g_power;
LifeStats g_stats;
Settings g_settings;
static EstopLoop g_estopLoop;
const char *g_estopReason = "";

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
bool g_lcd1Ok = false;
#if LCD_ENABLED
LcdDisplay g_lcd1;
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
MorsePlayer g_morse;
RobotMenu g_menu;
EventLog g_eventLog;
SpareSensors g_spare;
void pushAlert(const String &text, char kind) {
  g_menu.alarm(text.c_str(), kind);
  g_eventLog.add((String(F("ALARM ")) + text).c_str());
}
void showToast(const char *line1, const char *line2) { g_menu.toast(line1, line2); }
bool estopButtonPressed() { return g_estopLoop.isPressed(); }
void requestSetupAp() { g_webServer.requestSetupAp(); }

#if HALL_ENCODER_ENABLED
HallEncoder g_hall0;
HallEncoder g_hall1;
struct HallCalState {
  bool active{false};
  unsigned long startMs{0};
  unsigned long durationMs{5000UL};
};
static HallCalState g_hallCal;
#endif

static String g_rxLine;

static inline void publishEventJson(const String &jsonLine) {
  SERIAL_IO.println(jsonLine);
  g_robotState.recordEvent(jsonLine); // also served to the Pi over HTTP GET /events
  g_eventLog.add(jsonLine.c_str());
}

// Non-static entry for headers (stall, DS18B20 alerts): same serial + /events path.
void publishEventLine(const String &jsonLine) { publishEventJson(jsonLine); }

static inline void printJsonEscaped(Print &out, const String &s) {
  Protocol::printEscaped(out, s);
}

// The Arduino core would accept every new firmware at once; here it has to run for a while first.
extern "C" bool verifyRollbackLater() { return true; }
static void confirmFirmware(unsigned long now) {
  static bool done = false;
  if (done || now < OTA_CONFIRM_MS || robot.isDriving() || !g_webServer.isNetworkReady()) return;
  done = true;
  esp_ota_mark_app_valid_cancel_rollback(); // no effect on a firmware flashed over USB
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
    g_estopReason = reason ? reinterpret_cast<const char *>(reason) : "unknown";
    pushAlert(estopText(g_estopReason).alarm, 'e');
    g_stats.countStop();
    String ev = F("{\"ok\":true,\"event\":\"estop\",\"reason\":\"");
    ev += (reason ? String(reason) : String(F("unknown")));
    ev += F("\"}");
    publishEventJson(ev);
  }
}

// False while the E-STOP button is still pressed: the loop would latch again right away.
bool clearSafetyEstop() {
  if (g_estopLoop.isPressed()) return false;
  if (g_webServer.isUpdating()) return false; // the wheels stay off while the flash is written
  robot.clearEstop();
  g_nema.setEnabled(true);
  applySetting(SET_LIVE);
  lastHeartbeatMs = millis();
  // Re-armed without the Pi (it is off or crashed): do not stop again until its heartbeat is back.
  if (g_hbTimedOut) g_linkEverAlive = false;
  g_hbTimedOut = false;
  return true;
}

// 0 passive, 1 active, 2 both, 3 silent
void applySoundOutput(int out, uint16_t passiveHz) {
#if BUZZER_ENABLED
  g_buzzer.setMuted(out == 3);
  g_buzzer.setBoth(out == 2);
  g_buzzerBothEnabled = (out == 2);
  g_buzzerDefaultOut = (out == 1) ? BUZZER_OUT_QUIET : BUZZER_OUT_LOUD;
  g_buzzerFreqLoud = passiveHz;
  g_song.setDefaultOut(g_buzzerDefaultOut);
  cuteBuzzerInit();
#endif
}

bool isEncoderCalibrating() {
#if HALL_ENCODER_ENABLED
  return g_hallCal.active;
#else
  return false;
#endif
}

// Progress 0..1 for the LCD, < 0 = not running.
float encoderCalProgress() {
#if HALL_ENCODER_ENABLED
  if (g_hallCal.active) return (float)(millis() - g_hallCal.startMs) / g_hallCal.durationMs;
#endif
  return -1.0f;
}

void cancelEncoderCalibration() {
#if HALL_ENCODER_ENABLED
  g_hallCal.active = false;
#endif
}

void startEncoderCalibration(unsigned long durMs) {
#if HALL_ENCODER_ENABLED
  g_hallCal.durationMs = constrain(durMs, 500UL, 30000UL);
  g_hall0.reset();
  g_hall1.reset();
  g_hallCal.active = true;
  g_hallCal.startMs = millis();
#else
  (void)durMs;
#endif
}

static inline void tickEncoderCalibration() {
#if HALL_ENCODER_ENABLED
  if (!g_hallCal.active) return;
  if (millis() - g_hallCal.startMs < g_hallCal.durationMs) return;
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

  char counts[LCD_W + 1];
  snprintf(counts, sizeof(counts), "Sol %u  Sag %u", v0, v1);
  showToast(v0 && v1 ? "ENKODER TAMAM" : "TEKER DONMEDI", counts);
#endif
}

bool startLevelCalibration() { return robot.imu.startLevelCalibration(); }

static inline void tickLevelCalibration() {
  Imu::CalState st = robot.imu.calState();
  if (st != Imu::CAL_DONE && st != Imu::CAL_MOVED) return;
  robot.imu.ackCalibration();
  float p = 0.0f, r = 0.0f;
  robot.imu.getOffsets(p, r);
  bool ok = (st == Imu::CAL_DONE);
  if (ok) SentryStorage::saveImuOffsets(p, r);
  showToast(ok ? "DENGE AYARLANDI" : "KALIBRE OLMADI", ok ? "" : "Robot kipirdadi");
  String ev = F("{\"ok\":");
  ev += ok ? F("true,\"event\":\"imu_calibrated\",\"pitch\":") : F("false,\"event\":\"imu_calibration_failed\",\"pitch\":");
  ev += String(p, 2) + F(",\"roll\":") + String(r, 2) + '}';
  publishEventJson(ev);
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
  writePowerCompact(SERIAL_IO, g_power.snapshot());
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
      if (robot.isDriving() || robot.steppers.isEnabled()) triggerSafetyEstop(F("tilt")); // tipping: stop wheels
    }
  } else {
    g_cliffTicks = 0;
  }

  // Impact compares against a ~100 ms old attitude, independent of the IMU poll rate.
  static unsigned long s_reflexRefMs = 0;
  if ((unsigned long)(now - s_reflexRefMs) < 100UL) return;
  s_reflexRefMs = now;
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
  snap.power = g_power.snapshot();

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

// Battery policy cut the Pi: drop everything that draws power before the deep sleep.
static void enterLowPowerPeripherals() {
  g_webServer.requestRadioOff();
  g_statusLed.setBrightness(0);
  const String note[LCD_H] = {"", "PIL BITTI", "Uyku modu", ""};
  g_menu.showText(note, PDB_SLEEP_AFTER_MS + 5000UL);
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
  uint8_t estopBy = g_webServer.takeEstopRequest();
  if (estopBy) triggerSafetyEstop(estopBy == 3 ? F("update") : estopBy == 2 ? F("web") : F("cmd"));
  if (g_webServer.takeRestartRequest()) g_menu.act(ACT_REBOOT, 0, 0); // the new firmware is in place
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

bool g_avoidReversing = false;
#if ULTRA_ENABLED
// Obstacle reverse: AVOID_CONFIRM_HITS consecutive close echoes while driving forward in skate mode
// -> reverse until the obstacle clears (> AVOID_CLEAR_CM) or AVOID_MAX_REVERSE_MS, then drive 0.
// Never latches and never starts from standstill. Returns true on the edge that starts a reverse.
static uint8_t g_avoidHits = 0;
static unsigned long g_avoidSinceMs = 0;

static inline bool tickAvoid(bool freshEcho, bool near) {
  bool armed = g_avoidEnable && !robot.isEstopped() && robot.getMode() == MODE_SKATE;
  if (g_avoidReversing) {
    bool clear = isnan(g_ultraCm) || g_ultraCm > g_settings.get(SET_AVOID_CM) + (AVOID_CLEAR_CM - AVOID_DISTANCE_CM);
    if (!armed || clear || (unsigned long)(millis() - g_avoidSinceMs) >= AVOID_MAX_REVERSE_MS) {
      g_avoidReversing = false;
      g_avoidHits = 0;
      if (!robot.isEstopped()) robot.stopMotion();
    }
    return false;
  }
  if (!freshEcho) return false;
  bool forward = armed && robot.getDriveCmd() > 0.1f;
  g_avoidHits = (near && forward) ? (uint8_t)min(255, g_avoidHits + 1) : 0;
  if (g_avoidHits < AVOID_CONFIRM_HITS) return false;
  g_avoidReversing = true;
  g_avoidSinceMs = millis();
  robot.setDriveCmd(AVOID_REVERSE_SPEED);
  return true;
}
#endif

#if IR_HW_ENABLED
static inline void pollIrRemote(unsigned long now) {
  IrEvent e;
  if (!g_irHw.poll(e, now)) return;
  if (!e.repeat) {
    char ev[80];
    snprintf(ev, sizeof(ev), "{\"ok\":true,\"event\":\"ir_rx\",\"key\":\"%s\",\"code\":\"0x%08lX\"}", e.key, (unsigned long)e.code);
    publishEventJson(ev);
  }
  g_menu.irKey(e);
}
#endif

void stepControlLoopIteration() {
  drainIncomingCommands();
  Protocol::pollWireTimeout();

  unsigned long now = millis();
  // Always keep IMU fresh for Web Cockpit / GET /state (50 Hz in Skate/Telemetry, 20 Hz idle)
  unsigned long imuPeriodMs = (telemetryOn || robot.getMode() == MODE_SKATE) ? (unsigned long)IMU_POLL_MS : 50UL;
  if (robot.imu.isReady() && (unsigned long)(now - g_lastImuPollMs) >= imuPeriodMs) {
    g_lastImuPollMs = now;
    robot.imu.read();
    detectReflexEvents(); // tilt / cliff stop runs with or without serial telemetry
  }

  if (!robot.isDriving()) robot.imu.retry(now);
  tickLevelCalibration();
  if (g_estopLoop.pressed(now)) triggerSafetyEstop(F("button"));

  robot.update();
  if (robot.takeDriveTimeout()) publishEventJson(F("{\"ok\":true,\"event\":\"drive_timeout\"}"));

#if IR_HW_ENABLED
  pollIrRemote(now);
#endif

#if RFID_ENABLED
  // MFRC522 polls block ~25 ms (36 ms without a reader): <= 5 Hz and never while driving.
  static unsigned long s_lastRfidPollMs = 0;
  bool rfidHit = false;
  if (!robot.isDriving() && (unsigned long)(millis() - s_lastRfidPollMs) >= RFID_POLL_MS) {
    s_lastRfidPollMs = millis();
    rfidHit = g_rfid.poll();
  }
  if (rfidHit) {
    g_lastRfid = g_rfid.lastUid();
    String ev = F("{\"ok\":true,\"event\":\"rfid\",\"uid\":\"");
    ev += g_lastRfid + F("\"}");
    publishEventJson(ev);
    g_menu.card(g_lastRfid.c_str());
  }
#endif

  bool obstacleActive = false;
#if ULTRA_ENABLED
  bool freshEcho = g_ultra.measureIfDue(ULTRA_MEASURE_INTERVAL_MS);
  if (freshEcho) {
    g_ultraCm = g_ultra.lastCm();
  }
  bool obstacleNear = !isnan(g_ultraCm) && g_ultraCm > 0 && g_ultraCm < g_settings.get(SET_AVOID_CM);
  obstacleActive = obstacleNear && g_avoidEnable && (robot.getMode() == MODE_SKATE); // proximity cue
  if (tickAvoid(freshEcho, obstacleNear)) {
    showToast("ENGEL!", (String((int)lroundf(g_ultraCm)) + F("cm, geri gidiyor")).c_str());
    pushAlert(F("Engel"));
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

  g_stats.tick(now, robot.steppers.pos1(), robot.steppers.pos2(), robot.isDriving());
  g_spare.tick(now, robot.isDriving());
  confirmFirmware(now);
  g_menu.tick(now);
#if LCD_ENABLED
  if (g_lcd1Ok) g_lcd1.service();
#endif
#if BUZZER_ENABLED
  g_morse.tick(g_buzzer, g_buzzerDefaultOut, g_buzzerFreqLoud);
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
  g_power.tick(millis(), robot.isDriving());
  settingsTick(millis());
#if LASER_ENABLED
  if (g_lasers.expired(millis(), g_settings.getInt(SET_LASER_OFF) * 1000UL)) g_lasers.off();
#endif
  tickEncoderCalibration();

  if (telemetryOn && (millis() - lastTelemetryMs >= telemetryInterval)) {
    lastTelemetryMs = millis();
    printTelemetryJson();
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
  while (true) {
    stepControlLoopIteration();
    esp_task_wdt_reset();
    // STEP pulses come from the StepGen timer ISR, so the loop no longer busy-waits while driving.
    vTaskDelay(1);
  }
}

// Wi-Fi + HTTP on Core 0 next to the Wi-Fi stack (Arduino's loop() runs on Core 1).
void webTask(void *pvParameters) {
  (void)pvParameters;
  while (true) {
    g_webServer.tick();
    Clock::tickNetwork(g_webServer.isStaConnected());
    g_eventLog.tick(millis(), robot.isDriving());
    vTaskDelay(pdMS_TO_TICKS(2));
  }
}
#endif

void setup() {
  SERIAL_IO.begin(ROBOT_SERIAL_BAUD);
  delay(40);
  SERIAL_IO.println(F("{\"info\":\"boot_start\",\"board\":\"esp32s3-n16r8\"}"));
  SERIAL_IO.flush();

  // Woken from the low-battery deep sleep: measure only, sleep again unless the input recovered.
  if (PdbSleep::armed()) {
    Protocol::beginWire();
    if (!g_power.quickResumeCheck()) PdbSleep::enter(PdbSleep::resumeVoltage());
  }
  PdbSleep::releaseHolds();

  settingsLoad();
  Clock::begin();
  g_eventLog.begin();
  g_eventLog.add((String(F("ACILIS ")) + ROBOT_FW_VERSION + F(" neden: ") + bootReasonText()).c_str());
  g_stats.begin();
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
#if RFID_ENABLED
  g_lastRfid.reserve(16);
#endif
  g_lastSpeech.reserve(64);

  Protocol::beginWire();
  // Power board first: zero-current calibration runs while the motor rail is still idle.
  g_power.setEventSink(publishEventJson);
  g_power.setOledPage(OledPages::render);
  g_power.setLowPowerHook(enterLowPowerPeripherals);
#if defined(ARDUINO_ARCH_ESP32)
  g_power.begin(esp_reset_reason() == ESP_RST_POWERON);
#else
  g_power.begin(true);
#endif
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
  g_hall0.begin(HALL_PIN_0, ppr0, (bool)HALL_ANALOG_MODE);
  g_hall1.begin(HALL_PIN_1, ppr1, (bool)HALL_ANALOG_MODE);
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
    // 0x20 is the power board PCF8574 (Pi / motor power switch): never probe it as an LCD.
    const uint8_t scanCandidates[] = {0x27, 0x3F, 0x3E, 0x26, 0x21, 0x22, 0x23, 0x24, 0x25};
    for (size_t si = 0; si < sizeof(scanCandidates); ++si) {
      if (scanCandidates[si] == PDB_PCF8574_ADDR) {
        continue;
      }
      if (i2cDevicePresent(scanCandidates[si])) {
        lcd1Addr = scanCandidates[si];
        p1 = true;
        break;
      }
    }
  }
  g_lcd1Ok = p1;
  if (p1) g_lcd1.begin(lcd1Addr);
#endif
  const bool pdbOk = g_power.snapshot().ads_ok && g_power.snapshot().pcf_ok;
  bootInfo("lcd1", g_lcd1Ok);
  bootInfo("imu", robot.imu.isReady());
  bootInfo("pdb", pdbOk);
  bootStep(1, 5, "Guc karti", pdbOk, "Denge");
  bootStep(2, 5, "Denge", robot.imu.isReady(), "Kafa servo");
  bootStep(3, 5, "Kafa servo", robot.servos.driverOk(), "Sensorler");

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
  settingsApplyAll();
#if DS18_ENABLED
  g_ds18.begin(DS18_PIN);
#endif
#if I2C_SCAN_ENABLED
  I2cScan::report(SERIAL_IO, false); // spare-socket sensors + unknown devices
#endif
  g_menu.begin();
  bootStep(4, 5, "Sensorler", true, "Wi-Fi");

  g_statusLed.setState(LED_WIFI_CONNECTING);
  g_statusLed.renderImmediate();
  g_webServer.begin();
  bootStep(5, 5, "Wi-Fi", g_webServer.isNetworkReady(), "");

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

#if LCD_ENABLED
  g_lcd1.setAsync(true); // from here on LCD frames are diffed and written a few chars per loop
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
      1 // Core 1: control loop (+ StepGen timer ISR); Core 0: Wi-Fi stack + webTask
  );
  xTaskCreatePinnedToCore(webTask, "SentryWeb", 10240, NULL, 1, NULL, 0);
#endif
}

void loop() {
#if defined(ARDUINO_ARCH_ESP32)
  vTaskDelay(pdMS_TO_TICKS(1000)); // work lives in controlTask (Core 1) and webTask (Core 0)
#else
  g_webServer.tick();
  stepControlLoopIteration();
#endif
}
