#ifndef SENTRY_APP_COMMANDS_H
#define SENTRY_APP_COMMANDS_H

#include <Arduino.h>
#include "../xConfig.h"
#include "../xNvsStorage.h"
#include "../xProtocol.h"
#include "../xRobot.h"
#include "../peripherals/xStatusLed.h"
#include "xCuteBuzzer.h"
#include "xIdleMotion.h"
#include "xMenuBridge.h"
#include "xMorse.h"
#include "xPowerCommands.h"
#include "xMotion.h"
#include "xSettingsRuntime.h"
#include "../peripherals/xI2cScan.h"

// Globals owned by xMain.ino
extern Robot robot;
extern OnboardStatusLed g_statusLed;
extern unsigned long lastHeartbeatMs;
extern bool g_linkAlive;
extern bool g_linkEverAlive;
extern bool g_hbTimedOut;
extern bool telemetryOn;
extern unsigned long telemetryInterval;
extern unsigned long lastTelemetryMs;
extern String g_lastSpeech;
extern MorsePlayer g_morse;

void triggerSafetyEstop(const __FlashStringHelper *reason);
bool clearSafetyEstop();
void startEncoderCalibration(unsigned long durMs);
bool startLevelCalibration(); // asynchronous, saves the offsets when it finishes
bool isEncoderCalibrating();

#if RFID_ENABLED
#include "../xPeripherals.h"
extern RfidReader g_rfid;
extern String g_lastRfid;
#endif

#if HALL_ENCODER_ENABLED
#include "../peripherals/xHallEncoder.h"
extern HallEncoder g_hall0;
extern HallEncoder g_hall1;
#endif

#if ULTRA_ENABLED
#include "../xPeripherals.h"
extern Ultrasonic g_ultra;
extern float g_ultraCm;
extern bool g_avoidEnable;
#endif

#if LASER_ENABLED
#include "../xPeripherals.h"
extern LaserPair g_lasers;
#endif

#if BUZZER_ENABLED
#include "../xPeripherals.h"
extern BuzzerPair g_buzzer;
extern BuzzerSongPlayer g_song;
extern BuzzerOut g_buzzerDefaultOut;
extern bool g_buzzerBothEnabled;
extern uint16_t g_buzzerFreqLoud;
extern uint16_t g_buzzerFreqQuiet;
#endif

#if DS18_ENABLED
#include "../xPeripherals.h"
extern Ds18b20Manager g_ds18;
#endif

// Idle liveliness & head activity tracking
bool                 g_livOn          = false;
static float         g_livAmp         = 4.0f;
static float         g_livPanC        = 90.0f;
static float         g_livTiltC       = 90.0f;
static unsigned long g_livPeriodMs    = 4500;
static bool          g_livMicro       = false;
static unsigned long g_livPauseUntil  = 0;
unsigned long        g_lastHeadBusyMs = 0;

void noteManualHeadCommand(float pan, float tilt) {
  g_livPanC = Robot::limitPan(pan);
  g_livTiltC = Robot::limitTilt(tilt);
  g_livPauseUntil = millis() + 1500UL;
  g_lastHeadBusyMs = millis();
}

void applyLiveliness(int mode) {
  bool was = g_livOn;
  g_livMicro = (mode == 2);
  g_livOn = (mode > 0) && !robot.isEstopped();
  if (was && !g_livOn && !robot.isEstopped()) robot.head(g_livTiltC, g_livPanC);
}

static inline void livelinessTick() {
  if (!g_livOn || robot.isEstopped()) return;
  const long fadeMs = 1500;
  unsigned long now = millis();
  long since = (long)(now - g_livPauseUntil);
  if (since < 0) return;
  if (since > fadeMs) g_livPauseUntil = now - (since = fadeMs);
  float pan, tilt; // grows from nothing after a move of the head
  IdleMotion::offset(now, g_livAmp * since / fadeMs, g_livPeriodMs, g_livMicro, pan, tilt);
  robot.head(g_livTiltC + tilt, g_livPanC + pan);
}

// "sit":true switches to the driving mode before a wheel motion.
static inline bool wantsSit(const String &line) { return Protocol::parseJsonBoolAfter(line, F("\"sit\":"), false); }

static inline void handleJson(const String &line) {
  Print &out = Protocol::replyStream();
  String trimmed = line;
  trimmed.trim();

  if (trimmed.length() > 0 && trimmed[0] != '{') {
    if (trimmed.equalsIgnoreCase(F("cal"))) {
      if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
      robot.calibrateNeutral();
      noteManualHeadCommand(90.0f, 90.0f);
      Protocol::sendOk(F("calibrated"));
      return;
    }
    trimmed.toUpperCase();
    if (isIrKeyStr(trimmed)) {
      g_menu.key(trimmed.c_str(), false);
      Protocol::sendOk(F("ir_key"));
      return;
    }
  }

  bool hasSeq = false;
  long reqSeq = Protocol::parseJsonLongAfter(line, F("\"seq\":"), -1L, &hasSeq);
  Protocol::SeqScope _seqScope(hasSeq, reqSeq);

  bool hasAckSeq = false;
  long sval = Protocol::parseJsonLongAfter(line, F("\"ack_seq\":"), 0L, &hasAckSeq);
  if (hasAckSeq && sval > 0) {
    markNeopixelAck((uint16_t)sval);
  }

  String cmd = Protocol::parseJsonStringAfter(line, F("\"cmd\":"));
  if (cmd.length() == 0) {
    if (hasAckSeq) {
      if (hasSeq) Protocol::sendOk(F("ack"));
      return;
    }
    Protocol::sendErr(F("missing_cmd"));
    return;
  }

  if (handlePowerCommand(cmd, line)) return;

  if (cmd == F("hello")) {
    char ledHex[10] = {0};
    g_statusLed.currentHexColor(ledHex, sizeof(ledHex));
    out.print(F("{\"ok\":true,\"msg\":\"hello\",\"fw\":\""));
    out.print(F(ROBOT_FW_NAME));
    out.print(F("\",\"fw_ver\":\""));
    out.print(F(ROBOT_FW_VERSION));
    out.print(F("\",\"board\":\""));
    out.print(F(ROBOT_BOARD_NAME));
    out.print(F("\",\"led_pin\":"));
    out.print((int)STATUS_NEOPIXEL_PIN);
    out.print(F(",\"led_state\":\""));
    out.print(g_statusLed.stateCode());
    out.print(F("\",\"led_color\":\""));
    out.print(ledHex);
    out.print(F("\",\"servo_count\":"));
    out.print((int)SERVO_COUNT_TOTAL);
    out.print(F(",\"servo_pca9685\":"));
    out.print(SERVO_USE_PCA9685 ? F("true") : F("false"));
    out.print(F(",\"servo_pan_pin\":"));
    out.print((int)PIN_PAN);
    out.print(F(",\"servo_tilt_pin\":"));
    out.print((int)PIN_TILT);
    out.print(F(",\"pca9685_ok\":"));
    out.print(robot.servos.driverOk() ? F("true") : F("false"));
    out.print(F(",\"estop\":"));
    out.print(robot.isEstopped() ? F("true") : F("false"));
    out.print(F(",\"features\":[\"set_servo_index_deg\",\"set_pose\",\"stepper\",\"pid_enable\",\"pid_set\",\"track\",\"telemetry\",\"rfid\",\"ultra\",\"laser\",\"buzzer\",\"cute\",\"estop_clear\",\"status_led\",\"wifi_http\",\"power\",\"fan\",\"i2c_scan\",\"move\",\"drive_errors\",\"drive_ttl\",\"settings\",\"menu_act\",\"time_set\"]"));
    Protocol::endJsonReply(out);
    return;
  }

  if (cmd == F("hb")) {
    lastHeartbeatMs = millis();
    g_linkAlive = true;
    g_linkEverAlive = true;
    g_hbTimedOut = false;
    Protocol::sendOk(F("hb"));
    return;
  }

  if (cmd == F("hb_stop")) {
    g_linkEverAlive = false;
    g_linkAlive = false;
    g_hbTimedOut = false;
    Protocol::sendOk(F("hb_stopped"));
    return;
  }

  if (cmd == F("estop")) {
    g_hbTimedOut = false;
    bool web = Protocol::parseJsonStringAfter(line, F("\"src\":")) == F("web");
    triggerSafetyEstop(web ? F("web") : F("cmd"));
#if BUZZER_ENABLED
    g_buzzer.beepOn(BUZZER_OUT_LOUD, g_buzzerFreqLoud, 150);
#endif
    Protocol::sendOk(F("estopped"));
    return;
  }

  if (cmd == F("estop_clear")) {
    if (!clearSafetyEstop()) { Protocol::sendErr(estopButtonPressed() ? F("estop_button_pressed") : F("update_running")); return; }
    if (Protocol::parseJsonStringAfter(line, F("\"src\":")) != F("web")) { // a browser is not the Pi: no heartbeat follows
      g_linkAlive = true;
      g_linkEverAlive = true;
    }
    Protocol::sendOk(F("estop_cleared"));
    return;
  }

  if (cmd == F("time_set")) { // clock of the Pi (UTC seconds), for a robot without internet
    if (Clock::setFromHost((double)Protocol::parseJsonLongAfter(line, F("\"epoch\":"), 0L))) Protocol::sendOk(F("time_set"));
    else Protocol::sendErr(F("bad_epoch"));
    return;
  }

  if (cmd == F("settings_get")) { handleSettingsGet(); return; }
  if (cmd == F("settings_set")) { handleSettingsSet(line); return; }

  if (cmd == F("status_led")) {
    String mode = Protocol::parseJsonStringAfter(line, F("\"mode\":"));
    mode.trim();
    mode.toLowerCase();
    bool hasBri = false;
    long bri = Protocol::parseJsonLongAfter(line, F("\"brightness\":"), (long)g_statusLed.brightness(), &hasBri);
    if (hasBri) {
      settingLive(SET_LED, constrain(bri, 0L, 255L));
    }
    if (mode == F("test")) {
      long durMs = constrain(Protocol::parseJsonLongAfter(line, F("\"ms\":"), 3000L), 300L, 15000L);
      g_statusLed.triggerTest((unsigned long)durMs);
    }
    char ledHex[10] = {0};
    g_statusLed.currentHexColor(ledHex, sizeof(ledHex));
    out.print(F("{\"ok\":true,\"pin\":"));
    out.print((int)g_statusLed.pin());
    out.print(F(",\"brightness\":"));
    out.print((int)g_statusLed.brightness());
    out.print(F(",\"state\":\""));
    out.print(g_statusLed.stateCode());
    out.print(F("\",\"label\":\""));
    out.print(g_statusLed.stateLabel());
    out.print(F("\",\"color\":\""));
    out.print(ledHex);
    out.print('"');
    Protocol::endJsonReply(out);
    return;
  }

  if (cmd == F("ir_key")) {
    String key = Protocol::parseJsonStringAfter(line, F("\"key\":"));
    key.trim();
    key.toUpperCase();
    // "repeat":true = still held (wheels keep turning, lists scroll)
    if (isIrKeyStr(key) && g_menu.key(key.c_str(), Protocol::parseJsonBoolAfter(line, F("\"repeat\":"), false))) Protocol::sendOk(F("ir_key"));
    else Protocol::sendErr(F("bad_key"));
    return;
  }

  if (cmd == F("menu_goto")) {
    String menu = Protocol::parseJsonStringAfter(line, F("\"menu\":"));
    if (menu.length() == 0) menu = Protocol::parseJsonStringAfter(line, F("\"target\":"));
    menu.trim();
    menu.toLowerCase();
    const MenuPage page = menuPageFrom(menu.c_str());
    if (page == PG_COUNT || page == PG_OGRET) { Protocol::sendErr(F("bad_menu")); return; } // teaching starts with "menu_act"
    g_menu.open(page);
    Protocol::sendOk(String(F("menu_")) + menu);
    return;
  }

  if (cmd == F("menu_act")) { handleMenuAct(line); return; }

  if (cmd == F("lcd")) {
    // overlay = a note that must not cover the menu while somebody is using it
    const bool busy = Protocol::parseJsonBoolAfter(line, F("\"overlay\":"), false) && g_menu.busy();
    if (Protocol::parseJsonBoolAfter(line, F("\"restore\":"), false)) {
      g_menu.clearText();
      Protocol::sendOk(F("lcd_restored"));
      return;
    }
    if (busy) { Protocol::sendOk(F("lcd_skipped_pinned")); return; }
    String rows[LCD_H] = {
      Protocol::parseJsonStringAfter(line, F("\"l1\":")), Protocol::parseJsonStringAfter(line, F("\"l2\":")),
      Protocol::parseJsonStringAfter(line, F("\"l3\":")), Protocol::parseJsonStringAfter(line, F("\"l4\":"))};
    if (rows[0].length() + rows[1].length() + rows[2].length() + rows[3].length() == 0) {
      rows[1] = Protocol::parseJsonStringAfter(line, F("\"top\":"));
      if (rows[1].length() == 0) rows[1] = Protocol::parseJsonStringAfter(line, F("\"msg\":"));
      if (rows[1].length() == 0) { Protocol::sendErr(F("no_msg")); return; }
      rows[2] = Protocol::parseJsonStringAfter(line, F("\"bottom\":"));
    }
    g_menu.showText(rows);
    Protocol::sendOk(F("lcd_ok"));
    return;
  }

  if (cmd == F("rfid_last")) {
#if RFID_ENABLED
    out.print(F("{\"ok\":true,\"rfid\":\""));
    Protocol::printEscaped(out, g_lastRfid);
    out.print('"');
    Protocol::endJsonReply(out);
#else
    Protocol::sendErr(F("rfid_disabled"));
#endif
    return;
  }

  if (cmd == F("ultra_read")) {
#if ULTRA_ENABLED
    out.print(F("{\"ok\":true,\"cm\":"));
    if (isnan(g_ultraCm)) out.print(F("null"));
    else out.print(g_ultraCm, 1);
    Protocol::endJsonReply(out);
#else
    Protocol::sendErr(F("ultra_disabled"));
#endif
    return;
  }

  if (cmd == F("i2c_scan")) {
    if (robot.isDriving()) { Protocol::sendErr(F("busy_driving")); return; }
    I2cScan::report(out, true);
    return;
  }

  if (cmd == F("temp_read")) {
#if DS18_ENABLED
    g_ds18.forceRead();
    out.print(F("{\"ok\":true,\"temps\":["));
    for (int i = 0; i < DS18_SENSOR_COUNT; i++) {
      if (i > 0) out.print(',');
      float t = g_ds18.tempC(i);
      if (isnan(t)) out.print(F("null"));
      else out.print(t, 1);
    }
    out.print(']');
    Protocol::endJsonReply(out);
#else
    Protocol::sendErr(F("ds18_disabled"));
#endif
    return;
  }

  if (cmd == F("avoid")) {
#if ULTRA_ENABLED
    settingLive(SET_AVOID, Protocol::parseJsonBoolAfter(line, F("\"enable\":"), false) ? 1 : 0);
    Protocol::sendOk(g_avoidEnable ? F("avoid_on") : F("avoid_off"));
#else
    Protocol::sendErr(F("ultra_disabled"));
#endif
    return;
  }

  if (cmd == F("laser")) {
#if LASER_ENABLED
    if (robot.isEstopped() && Protocol::parseJsonBoolAfter(line, F("\"on\":"), false)) {
      Protocol::sendErr(F("estopped"));
      return;
    }
    bool both = Protocol::parseJsonBoolAfter(line, F("\"both\":"), false);
    int id = (int)Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L);
    if (Protocol::parseJsonBoolAfter(line, F("\"on\":"), false)) {
      if (both) { g_lasers.bothOn(); Protocol::sendOk(F("laser_both_on")); }
      else if (id == 1 || id == 2) { g_lasers.oneOn((uint8_t)id); Protocol::sendOk(F("laser_on")); }
      else { Protocol::sendErr(F("bad_id")); }
    } else {
      g_lasers.off();
      Protocol::sendOk(F("laser_off"));
    }
#else
    Protocol::sendErr(F("laser_disabled"));
#endif
    return;
  }

  if (cmd == F("sound")) {
#if BUZZER_ENABLED
    String outMode = Protocol::parseJsonStringAfter(line, F("\"out\":"));
    if (outMode.length() == 0) outMode = Protocol::parseJsonStringAfter(line, F("\"mode\":"));
    if (outMode == F("loud")) {
      settingLive(SET_SOUND_OUT, 0);
      Protocol::sendOk(F("sound_out_loud"));
      return;
    }
    if (outMode == F("quiet")) {
      settingLive(SET_SOUND_OUT, 1);
      Protocol::sendOk(F("sound_out_quiet"));
      return;
    }
    bool hasBoth = false;
    bool bothEn = Protocol::parseJsonBoolAfter(line, F("\"both\":"), false, &hasBoth);
    if (hasBoth) {
      settingLive(SET_SOUND_OUT, bothEn ? 2 : 0);
      Protocol::sendOk(bothEn ? F("sound_both_on") : F("sound_both_off"));
      return;
    }
    Protocol::sendErr(F("bad_out"));
#else
    Protocol::sendErr(F("buzzer_disabled"));
#endif
    return;
  }

  if (cmd == F("buzzer")) {
#if BUZZER_ENABLED
    int freq = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"freq\":"), 2200L), 200L, 4000L);
    int ms   = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"ms\":"), 60L), 1L, 60000L);

    BuzzerOut bOut = g_buzzerDefaultOut;
    String outName = Protocol::parseJsonStringAfter(line, F("\"out\":"));
    if (outName == F("loud")) bOut = BUZZER_OUT_LOUD;
    else if (outName == F("quiet")) bOut = BUZZER_OUT_QUIET;

    g_buzzer.beepOn(bOut, (uint16_t)freq, (uint16_t)ms);
    Protocol::sendOk(F("beep"));
#else
    Protocol::sendErr(F("buzzer_disabled"));
#endif
    return;
  }

  if (cmd == F("sound_play")) {
#if BUZZER_ENABLED
    String name = Protocol::parseJsonStringAfter(line, F("\"name\":"));
    BuzzerOut bOut = g_buzzerDefaultOut;
    String outName = Protocol::parseJsonStringAfter(line, F("\"out\":"));
    if (outName == F("loud")) bOut = BUZZER_OUT_LOUD;
    else if (outName == F("quiet")) bOut = BUZZER_OUT_QUIET;

    if (name.length() == 0) { Protocol::sendErr(F("no_name")); return; }
    g_buzzer.stop();
    g_song.play(name, bOut);
    Protocol::sendOk(F("sound_play"));
#else
    Protocol::sendErr(F("buzzer_disabled"));
#endif
    return;
  }

  if (cmd == F("speech")) {
    String txt = Protocol::parseJsonStringAfter(line, F("\"text\":"));
    if (txt.length() == 0) { Protocol::sendErr(F("no_text")); }
    else { g_lastSpeech = txt; Protocol::sendOk(F("speech_ok")); }
    return;
  }

  if (cmd == F("speech_play")) {
    if (g_lastSpeech.length() == 0) { Protocol::sendErr(F("no_speech")); return; }
    if (g_morse.start(g_lastSpeech)) Protocol::sendOk(F("speech_playing"));
    else Protocol::sendErr(F("bad_text"));
    return;
  }

  if (cmd == F("cute")) {
#if BUZZER_ENABLED
    String name = Protocol::parseJsonStringAfter(line, F("\"name\":"));
    if (name.length() == 0) { Protocol::sendErr(F("no_name")); return; }
    bool ok = playCuteSoundByName(name, true);
    if (ok) Protocol::sendOk(F("cute_played"));
    else Protocol::sendErr(F("unknown_cute_name"));
#else
    Protocol::sendErr(F("buzzer_disabled"));
#endif
    return;
  }

  if (cmd == F("set_servo")) {
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    bool hasIdx = false;
    int idx = (int)Protocol::parseJsonLongAfter(line, F("\"index\":"), -1L, &hasIdx);
    float deg = Protocol::parseJsonFloatAfter(line, F("\"deg\":"), 90.0f);
    if (hasIdx && idx >= 0 && idx < SERVO_COUNT_TOTAL) {
      robot.writeServoLimited(idx, deg);
      noteManualHeadCommand(
          (idx == 0) ? deg : robot.servos.getTarget(0),
          (idx == 1) ? deg : robot.servos.getTarget(1));
      Protocol::sendOk();
    } else {
      Protocol::sendErr(F("bad_index"));
    }
    return;
  }

  if (cmd == F("set_pose")) {
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    int pk = Protocol::findKey(line, F("\"pose\":"));
    int lb = (pk >= 0) ? line.indexOf('[', pk) : line.indexOf('[');
    int rb = (lb >= 0) ? line.indexOf(']', lb + 1) : -1;
    if (lb > 0 && rb > lb) {
      uint8_t pose[SERVO_COUNT_TOTAL];
      int i = 0;
      String nums = line.substring(lb + 1, rb);
      nums += ',';
      int s = 0;
      for (int k = 0; k < (int)nums.length() && i < SERVO_COUNT_TOTAL; k++) {
        if (nums[k] == ',') {
          pose[i++] = (uint8_t)constrain(nums.substring(s, k).toInt(), 0, 180);
          s = k + 1;
        }
      }
      long durMs = Protocol::parseJsonLongAfter(line, F("\"duration_ms\":"), 0L);
      if (i == SERVO_COUNT_TOTAL) {
        robot.writePoseLimited(pose);
        if (durMs > 0) robot.servos.arriveWithin((float)durMs / 1000.0f);
        noteManualHeadCommand((float)pose[0], (float)pose[1]);
        Protocol::sendOk();
        return;
      }
    }
    Protocol::sendErr(F("bad_pose"));
    return;
  }

  if (cmd == F("stepper")) {
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    bool vel = (Protocol::parseJsonStringAfter(line, F("\"mode\":")) == F("vel"));
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    long val = Protocol::parseJsonLongAfter(line, F("\"value\":"), 0L);
    if (vel) { robot.steppers.setSpeedOne(id, (float)val); }
    else { robot.steppers.moveToOne(id, val); }
    bool hasDrive = false;
    long d = Protocol::parseJsonLongAfter(line, F("\"drive\":"), 0L, &hasDrive);
    const char *why = hasDrive ? requestDrive((float)d, 0.0f, 0, false) : nullptr;
    if (why) { Protocol::sendErr(String(why)); return; }
    Protocol::sendOk();
    return;
  }

  if (cmd == F("home")) {
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    StepperPair::HomeResult hr = robot.steppers.homeBoth();
    if (hr == StepperPair::HOME_OK) Protocol::sendOk(F("homed"));
    else if (hr == StepperPair::HOME_NO_LIMITS) Protocol::sendErr(F("no_limit_switches"));
    else Protocol::sendErr(F("home_timeout"));
    return;
  }

  if (cmd == F("zero_now")) { robot.steppers.zeroNow(); Protocol::sendOk(F("zeroed_now")); return; }

  if (cmd == F("zero_set")) {
    long p1 = Protocol::parseJsonLongAfter(line, F("\"p1\":"), 0L);
    long p2 = Protocol::parseJsonLongAfter(line, F("\"p2\":"), 0L);
    robot.steppers.zeroSet(p1, p2);
    Protocol::sendOk(F("zero_set"));
    return;
  }

  if (cmd == F("stepper_cfg")) {
    bool hasMax = false, hasAcc = false;
    float v = Protocol::parseJsonFloatAfter(line, F("\"maxSpeed\":"), 0.0f, &hasMax);
    float a = Protocol::parseJsonFloatAfter(line, F("\"accel\":"), 0.0f, &hasAcc);
    if (hasMax) robot.steppers.setMaxSpeed(v);
    if (hasAcc) {
      g_settings.put(SET_ACCEL, a);
      robot.steppers.setAcceleration(a);
    }
    Protocol::sendOk(F("stepper_cfg"));
    return;
  }

  if (cmd == F("pid_enable")) {
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    bool en = Protocol::parseJsonBoolAfter(line, F("\"enable\":"), false);
    if (en && robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    robot.steppers.enablePid(id, en);
    Protocol::sendOk(en ? F("pid_enabled") : F("pid_disabled"));
    return;
  }

  if (cmd == F("pid_set")) {
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    float curKp = 0, curKi = 0, curKd = 0;
    robot.steppers.getPidGains(id, curKp, curKi, curKd);
    bool hasKp = false, hasKi = false, hasKd = false, hasTgt = false;
    float nKp = Protocol::parseJsonFloatAfter(line, F("\"kp\":"), curKp, &hasKp);
    float nKi = Protocol::parseJsonFloatAfter(line, F("\"ki\":"), curKi, &hasKi);
    float nKd = Protocol::parseJsonFloatAfter(line, F("\"kd\":"), curKd, &hasKd);
    if (hasKp || hasKi || hasKd) {
      robot.steppers.configurePid(id, hasKp ? nKp : curKp, hasKi ? nKi : curKi, hasKd ? nKd : curKd);
      settingsSyncPid();
    }
    float t = Protocol::parseJsonFloatAfter(line, F("\"target\":"), 0.0f, &hasTgt);
    if (hasTgt) {
      if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
      robot.steppers.setTargetSpeed(id, t);
    }
    Protocol::sendOk(F("pid_set"));
    return;
  }

  if (cmd == F("pid_status")) {
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    float measured = robot.steppers.getMeasuredSpeed(id);
    float target = robot.steppers.getPidTarget(id);
    bool stalled = robot.steppers.isStalled(id);
    out.print(F("{\"ok\":true,\"id\":"));
    out.print(id);
    out.print(F(",\"measured\":"));
    out.print(measured, 1);
    out.print(F(",\"target\":"));
    out.print(target, 1);
    out.print(F(",\"stalled\":"));
    out.print(stalled ? F("true") : F("false"));
    Protocol::endJsonReply(out);
    return;
  }

  if (cmd == F("pid_save")) {
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    robot.steppers.savePidToEeprom(id);
    Protocol::sendOk(F("pid_saved"));
    return;
  }

  if (cmd == F("pid_load")) {
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    bool ok = robot.steppers.loadPidFromEeprom(id);
    if (ok) Protocol::sendOk(F("pid_loaded")); else Protocol::sendErr(F("pid_not_saved"));
    return;
  }

  if (cmd == F("pid_clear_stall")) {
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    robot.steppers.clearStall(id);
    Protocol::sendOk(F("stall_cleared"));
    return;
  }

  if (cmd == F("pid_reset")) {
    int id = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"id\":"), 0L), 0L, 1L);
    robot.steppers.resetPidIntegrator(id);
    Protocol::sendOk(F("pid_reset"));
    return;
  }

  if (cmd == F("calibrate") || cmd == F("cal")) {
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    robot.calibrateNeutral();
    noteManualHeadCommand(90.0f, 90.0f);
    Protocol::sendOk(F("calibrated"));
    return;
  }
  if (cmd == F("stand")) { robot.setModeStand(); Protocol::sendOk(F("stand")); return; }
  if (cmd == F("sit")) { robot.setModeSit(); Protocol::sendOk(F("sit")); return; }

  if (cmd == F("imu_read")) {
    robot.imu.read();
    out.print(F("{\"ok\":true,\"pitch\":"));
    out.print(robot.imu.getPitch(), 2);
    out.print(F(",\"roll\":"));
    out.print(robot.imu.getRoll(), 2);
    out.print(F(",\"msg\":\"pitch="));
    out.print(robot.imu.getPitch(), 2);
    out.print(F(",roll="));
    out.print(robot.imu.getRoll(), 2);
    out.print('"');
    Protocol::endJsonReply(out);
    return;
  }

  if (cmd == F("imu_cal")) {
    if (robot.isDriving()) { Protocol::sendErr(F("busy_driving")); return; }
    if (startLevelCalibration()) Protocol::sendOk(F("imu_calibrating")); // result: imu_calibrated event
    else Protocol::sendErr(F("imu_missing"));
    return;
  }

  if (cmd == F("drive")) {
    bool hasValue = false;
    long v = Protocol::parseJsonLongAfter(line, F("\"value\":"), 0L, &hasValue);
    if (!hasValue) { Protocol::sendErr(F("missing_value")); return; }
    long turn = Protocol::parseJsonLongAfter(line, F("\"turn\":"), 0L);
    long ttl = Protocol::parseJsonLongAfter(line, F("\"ttl_ms\":"), 0L); // dead-man, 0 = until the next command
    if (ttl != 0 && (ttl < DRIVE_TTL_MIN_MS || ttl > DRIVE_TTL_MAX_MS)) { Protocol::sendErr(F("bad_ttl_ms")); return; }
    if (v == 0 && turn == 0) { robot.stopMotion(); Protocol::sendOk(F("drive_stop")); return; } // never latches
    const char *why = requestDrive((float)v, (float)turn, (unsigned long)ttl, wantsSit(line));
    if (why) { Protocol::sendErr(String(why)); return; }
    Protocol::sendOk(F("drive_set"));
    return;
  }

  if (cmd == F("move")) {
    bool hasL = false, hasR = false;
    long left = Protocol::parseJsonLongAfter(line, F("\"left\":"), 0L, &hasL);
    long right = Protocol::parseJsonLongAfter(line, F("\"right\":"), 0L, &hasR);
    if (!hasL && !hasR) { Protocol::sendErr(F("missing_steps")); return; }
    const char *why = motionGate(wantsSit(line));
    if (why) { Protocol::sendErr(String(why)); return; }
    float speed = Protocol::parseJsonFloatAfter(line, F("\"speed\":"), 0.0f);
    robot.moveRelative(left, right, fabsf(speed));
    Protocol::sendOk(F("move_started"));
    return;
  }

  if (cmd == F("eeprom_save")) {
    float p = 0.0f, r = 0.0f;
    robot.imu.getOffsets(p, r);
    SentryStorage::saveImuOffsets(p, r);
    Protocol::sendOk(F("saved"));
    return;
  }

  if (cmd == F("eeprom_load")) {
    float p = 0.0f, r = 0.0f;
    if (SentryStorage::loadImuOffsets(p, r)) {
      robot.imu.setOffsets(p, r);
      Protocol::sendOk(F("loaded"));
    } else {
      Protocol::sendErr(F("no_data"));
    }
    return;
  }

  if (cmd == F("encoder_calibrate")) {
#if HALL_ENCODER_ENABLED
    unsigned long dur = (unsigned long)constrain(Protocol::parseJsonLongAfter(line, F("\"duration_ms\":"), 5000L), 500L, 30000L);
    startEncoderCalibration(dur);
    Protocol::sendOk(F("encoder_calibrating"));
#else
    Protocol::sendErr(F("halls_disabled"));
#endif
    return;
  }

  if (cmd == F("policy")) {
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    int pk = Protocol::findKey(line, F("\"pose\":"));
    if (pk >= 0) {
      int lb = line.indexOf('[', pk);
      int rb = (lb >= 0) ? line.indexOf(']', lb + 1) : -1;
      if (lb > 0 && rb > lb) {
        uint8_t pose[SERVO_COUNT_TOTAL];
        int i = 0;
        String nums = line.substring(lb + 1, rb);
        nums += ',';
        int s = 0;
        for (int k = 0; k < (int)nums.length() && i < SERVO_COUNT_TOTAL; k++) {
          if (nums[k] == ',') {
            pose[i++] = (uint8_t)constrain(nums.substring(s, k).toInt(), 0, 180);
            s = k + 1;
          }
        }
        // Always enforce mechanical Pan/Tilt angle limits cleanly
        if (i == SERVO_COUNT_TOTAL) {
          robot.writePoseLimited(pose);
          noteManualHeadCommand((float)pose[0], (float)pose[1]);
        }
      }
    }

    int sk = Protocol::findKey(line, F("\"steppers\":"));
    if (sk >= 0) {
      int ls = line.indexOf('[', sk);
      int rs = (ls >= 0) ? line.indexOf(']', ls + 1) : -1;
      if (ls > 0 && rs > ls) {
        String nums = line.substring(ls + 1, rs);
        nums += ',';
        long v[2] = {0, 0};
        int i = 0;
        int s = 0;
        for (int k = 0; k < (int)nums.length() && i < 2; k++) {
          if (nums[k] == ',') {
            v[i++] = nums.substring(s, k).toInt();
            s = k + 1;
          }
        }
        if (i >= 1) robot.steppers.setSpeedOne(0, (float)v[0]);
        if (i >= 2) robot.steppers.setSpeedOne(1, (float)v[1]);
      }
    }

    Protocol::sendOk(F("policy_applied"));
    return;
  }

  if (cmd == F("track")) {
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    float tilt = robot.servos.getTarget(1);
    float pan  = robot.servos.getTarget(0);
    bool hasT = false, hasP = false, hasD = false;

    float tVal = Protocol::parseJsonFloatAfter(line, F("\"head_tilt\":"), tilt, &hasT);
    if (!hasT) tVal = Protocol::parseJsonFloatAfter(line, F("\"tilt\":"), tilt, &hasT);
    if (hasT) tilt = tVal;

    float pVal = Protocol::parseJsonFloatAfter(line, F("\"head_pan\":"), pan, &hasP);
    if (!hasP) pVal = Protocol::parseJsonFloatAfter(line, F("\"pan\":"), pan, &hasP);
    if (hasP) pan = pVal;

    long drive = Protocol::parseJsonLongAfter(line, F("\"drive\":"), 0L, &hasD);
    if (hasT || hasP) {
      robot.head(tilt, pan);
      noteManualHeadCommand(pan, tilt);
    }
    const char *why = nullptr;
    if (hasD && drive != 0) why = requestDrive((float)drive, 0.0f, 0, false);
    else if (hasD) robot.setDriveCmd(0.0f);
    Protocol::sendOk(why ? F("track_head_only") : F("track_ack")); // drive refused (standing, rail off, ...)
    return;
  }

  if (cmd == F("get_state")) {
    robot.imu.read();
    char ledHex[10] = {0};
    g_statusLed.currentHexColor(ledHex, sizeof(ledHex));
    out.print(F("{\"ok\":true,\"mode\":"));
    out.print(robot.getMode() == MODE_HEAD_TRACK ? F("\"stand\"") : F("\"sit\""));
    out.print(F(",\"estop\":"));
    out.print(robot.isEstopped() ? F("true") : F("false"));
    out.print(F(",\"servo_pca9685\":"));
    out.print(SERVO_USE_PCA9685 ? F("true") : F("false"));
    out.print(F(",\"pca9685_ok\":"));
    out.print(robot.servos.driverOk() ? F("true") : F("false"));
    out.print(F(",\"i2c_errors\":"));
    out.print((unsigned long)Protocol::getI2cErrorCount());
    out.print(F(",\"pitch\":"));
    out.print(robot.imu.getPitch(), 2);
    out.print(F(",\"roll\":"));
    out.print(robot.imu.getRoll(), 2);
    out.print(F(",\"pose\":["));
    for (int i = 0; i < SERVO_COUNT_TOTAL; i++) {
      if (i) out.print(',');
      out.print((int)robot.servos.get(i));
    }
    out.print(F("],\"stepper_pos\":["));
    out.print(robot.steppers.pos1());
    out.print(',');
    out.print(robot.steppers.pos2());
    out.print(F("],\"led_state\":\""));
    out.print(g_statusLed.stateCode());
    out.print(F("\",\"led_color\":\""));
    out.print(ledHex);
    out.print('"');
    Protocol::endJsonReply(out);
    return;
  }

  if (cmd == F("telemetry_start")) {
    bool hasInt = false;
    long v = Protocol::parseJsonLongAfter(line, F("\"interval_ms\":"), (long)telemetryInterval, &hasInt);
    if (hasInt && v > 0) {
      telemetryInterval = max((unsigned long)TELEMETRY_MIN_INTERVAL_MS, (unsigned long)v);
    }
    telemetryOn = true;
    lastTelemetryMs = millis();
    Protocol::sendOk(F("telemetry_on"));
    return;
  }

  if (cmd == F("telemetry_stop")) {
    telemetryOn = false;
    Protocol::sendOk(F("telemetry_off"));
    return;
  }

  if (cmd == F("tune")) {
    bool hasServoSpd = false;
    float sSpd = Protocol::parseJsonFloatAfter(line, F("\"servo_speed\":"), 0.0f, &hasServoSpd);
    if (hasServoSpd && sSpd > 0.0f) {
      g_settings.put(SET_SERVO, sSpd);
      robot.setServoSpeed(sSpd);
    }

    int pStart = -1, pEnd = -1;
    if (Protocol::findObjectBounds(line, F("\"pid\":"), pStart, pEnd)) {
      float kp = 0, ki = 0, kd = 0;
      robot.steppers.getPidGains(0, kp, ki, kd);
      kp = Protocol::parseJsonFloatAfter(line, F("\"kp\":"), kp, nullptr, pStart, pEnd);
      ki = Protocol::parseJsonFloatAfter(line, F("\"ki\":"), ki, nullptr, pStart, pEnd);
      kd = Protocol::parseJsonFloatAfter(line, F("\"kd\":"), kd, nullptr, pStart, pEnd);
      robot.steppers.configurePid(0, kp, ki, kd);
      robot.steppers.configurePid(1, kp, ki, kd);
      settingsSyncPid();
    }

    int sStart = -1, sEnd = -1;
    if (Protocol::findObjectBounds(line, F("\"skate\":"), sStart, sEnd)) {
      float skp = 0, ski = 0, skd = 0;
      robot.getSkateGains(skp, ski, skd);
      float smax = robot.getSkateSpeedLimit();
      skp  = Protocol::parseJsonFloatAfter(line, F("\"kp\":"),  skp,  nullptr, sStart, sEnd);
      ski  = Protocol::parseJsonFloatAfter(line, F("\"ki\":"),  ski,  nullptr, sStart, sEnd);
      skd  = Protocol::parseJsonFloatAfter(line, F("\"kd\":"),  skd,  nullptr, sStart, sEnd);
      smax = Protocol::parseJsonFloatAfter(line, F("\"max\":"), smax, nullptr, sStart, sEnd);
      robot.setSkateGains(skp, ski, skd);
      robot.setSkateSpeedLimit(smax);
    }

    Protocol::sendOk(F("tuned"));
    return;
  }

  if (cmd == F("liveliness")) {
    bool enable = Protocol::parseJsonBoolAfter(line, F("\"enable\":"), false);
    if (!enable) {
      settingLive(SET_LIVE, 0);
      Protocol::sendOk(F("liveliness_off"));
      return;
    }
    if (robot.isEstopped()) { Protocol::sendErr(F("estopped")); return; }
    bool hasAmp = false, hasPer = false, hasPan = false, hasTilt = false;
    float amp = Protocol::parseJsonFloatAfter(line, F("\"amplitude_deg\":"), g_livAmp, &hasAmp);
    long per = Protocol::parseJsonLongAfter(line, F("\"period_ms\":"), (long)g_livPeriodMs, &hasPer);
    float panC = Protocol::parseJsonFloatAfter(line, F("\"pan_center\":"), g_livPanC, &hasPan);
    float tiltC = Protocol::parseJsonFloatAfter(line, F("\"tilt_center\":"), g_livTiltC, &hasTilt);
    if (hasAmp) g_livAmp = amp;
    if (hasPer && per > 0) g_livPeriodMs = (unsigned long)per;
    if (hasPan) g_livPanC = panC;
    if (hasTilt) g_livTiltC = tiltC;
    int mode = (Protocol::parseJsonStringAfter(line, F("\"mode\":")) == F("micro")) ? 2 : 1;
    g_settings.put(SET_LIVE, mode);
    applyLiveliness(mode);
    Protocol::sendOk(F("liveliness_on"));
    return;
  }

  Protocol::sendErr(F("unknown_cmd"));
}

#endif // SENTRY_APP_COMMANDS_H
