// The LCD menu on the robot: keys in (IR remote, web, Pi), actions out, frames to the panel and to
// the web mirror. The pages themselves are plain C++ in app/menu/.
#ifndef SENTRY_APP_MENU_BRIDGE_H
#define SENTRY_APP_MENU_BRIDGE_H

#include "menu/xMenu.h"
#include "xAlerts.h"
#include "xCuteBuzzer.h"
#include "xLcdHub.h"
#include "xMenuFeed.h"
#include "xSettingsRuntime.h"

extern OnboardStatusLed g_statusLed;
void triggerSafetyEstop(const __FlashStringHelper *reason); // xMain.ino
bool clearSafetyEstop();
void startEncoderCalibration(unsigned long durMs);
void cancelEncoderCalibration();
bool startLevelCalibration();
void requestSetupAp();
void noteManualHeadCommand(float pan, float tilt); // xCommands.h
#if BUZZER_ENABLED
extern BuzzerPair g_buzzer;
extern BuzzerSongPlayer g_song;
extern BuzzerOut g_buzzerDefaultOut;
extern uint16_t g_buzzerFreqLoud;
#endif
#if IR_HW_ENABLED
extern IrKeyReader g_irHw;
#endif

class RobotMenu : public MenuHost {
public:
  RobotMenu() : _feed(_d), _menu(*this, _d) {}

  void begin() {
    _feed.begin();
    loadPoses();
  }

  void tick(unsigned long now) {
    runTimers(now);
    if ((unsigned long)(now - _drawMs) < MENU_REFRESH_MS) return;
    _drawMs = now;
    _feed.tick(now);
    if (_menu.page() != PG_I2C) _scanned = false;
    else if (!_scanned && !robot.isDriving()) { _scanned = true; _feed.scanBus(); }
    draw(now);
    if (!robot.isDriving() && (unsigned long)(now - _resyncMs) >= LCD_RESYNC_MS) {
      _resyncMs = now;
#if LCD_ENABLED
      if (g_lcd1Ok) g_lcd1.resync();
#endif
    }
  }

  // ---------- input ----------
  bool key(const char *name, bool repeat) {
    const MenuKey k = menuKeyFrom(name);
    if (k == KEY_NONE) return false;
    if (!repeat && g_settings.on(SET_BEEP)) beep(KEY_BEEP_MS);
    const unsigned long now = millis();
    _feed.tick(now); // decide on the state of this moment, react at once
    _menu.key(k, repeat, now);
    _feed.tick(now);
    draw(now);
    return true;
  }

#if IR_HW_ENABLED
  void irKey(const IrEvent &e) {
    if (_d.learnStep >= 0) { if (!e.repeat) learn(e.code); }
    else key(e.key, e.repeat);
  }
#endif

  // ---------- output from the rest of the firmware ----------
  void toast(const char *a, const char *b) { _menu.toast(a, b, millis()); }
  void alarm(const char *text, char kind) { _feed.alarm(text, kind); }
  void card(const char *uid) {
    _feed.card(uid);
    if (_menu.atHome()) toast("KART OKUNDU", _d.cards[0] + 6);
  }
  // Text of the Pi. Four rows as they are when they fit, else wrapped as one text.
  void showText(const String rows[LCD_H], unsigned long ms = MENU_PI_TEXT_MS) {
    char lines[LCD_H][LCD_W + 1], all[LCD_H * 48] = "", one[48];
    bool fits = true;
    for (uint8_t r = 0; r < LCD_H; ++r) {
      LcdText::ascii(rows[r].c_str(), one, sizeof(one));
      fits = fits && strlen(one) <= LCD_W;
      strlcpy(lines[r], one, sizeof(lines[r]));
      if (one[0]) { if (all[0]) strlcat(all, " ", sizeof(all)); strlcat(all, one, sizeof(all)); }
    }
    if (!fits) LcdText::wrap(all, lines);
    const char *const p[LCD_H] = {lines[0], lines[1], lines[2], lines[3]};
    _menu.showText(p, millis(), ms);
  }
  void clearText() { _menu.clearText(); }
  // Somebody is using the menu: notes of the Pi must not cover it.
  bool busy() const { return !_menu.atHome() || _d.estop || _d.job; }
  void open(MenuPage p) { _menu.open(p); }
  MenuPage page() const { return _menu.page(); }
  const MenuData &data() const { return _d; }

  // ---------- MenuHost ----------
  void setting(SettingId id, float v, bool save) override {
    if (save) settingSave(id, v);
    else settingLive(id, v);
  }

  const char *act(MenuAct what, int a, int b) override {
    switch (what) {
      case ACT_ESTOP: triggerSafetyEstop(F("ir")); return nullptr;
      case ACT_REARM: return clearSafetyEstop() ? nullptr : estopButtonPressed() ? "DUGME BASILI" : "GUNCELLEME SURUYOR";
      case ACT_DRIVE: {
        const float v = g_settings.get(SET_SPEED);
        return refusalText(requestDrive(a * v, b * v * (a ? 0.5f : MENU_TURN_RATIO), MENU_DRIVE_TTL_MS, true));
      }
      case ACT_STOP: if (robot.isDriving()) robot.stopMotion(); return nullptr;
      case ACT_SIT:
        if (robot.getMode() == MODE_SKATE) robot.setModeStand();
        else robot.setModeSit();
        return nullptr;
      case ACT_ZERO_POS: robot.steppers.zeroNow(); return nullptr;
      case ACT_STEP: {
        const char *why = wheelGate();
        if (!why) robot.steppers.moveByOne((uint8_t)a, b);
        return refusalText(why);
      }
      case ACT_CLEAR_STALL: robot.steppers.clearStall(0); robot.steppers.clearStall(1); return nullptr;
      case ACT_CAL_ENCODER: startEncoderCalibration(ENCODER_CAL_MS); return nullptr;
      case ACT_CAL_IMU: return startLevelCalibration() ? nullptr : "DENGE SENSORU YOK";
      case ACT_CAL_CURRENT: return refusalText(g_power.calibrate(PWR_RAIL_MOTOR, robot.isDriving()));
      case ACT_CAL_CANCEL: cancelEncoderCalibration(); robot.imu.ackCalibration(); return nullptr;
      case ACT_HEAD: return moveHead(a, b);
      case ACT_HEAD_PRESET: return moveHead(_pose[a % POSES][0], _pose[a % POSES][1]);
      case ACT_HEAD_SAVE: savePose((uint8_t)(a % POSES)); return nullptr;
      case ACT_RAIL_MOTOR: return refusalText(g_power.setMotorRail(!g_power.snapshot().rail_motor));
      case ACT_RAIL_PI: return refusalText(Lists::piIsOn(_d) ? g_power.shutdownPi() : g_power.powerOnPi());
      case ACT_LASER: return toggleLaser((uint8_t)a);
      case ACT_LED_TEST: g_statusLed.triggerTest(3000); return nullptr;
      case ACT_SONG: playSong(a); return nullptr;
      case ACT_CUTE: playCuteSound((CuteSoundKey)a, true); return nullptr;
      case ACT_SETUP_AP:
        if (strlen(WIFI_AP_PASS) < 8) return "AG SIFRESI YOK"; // never an open access point
        requestSetupAp();
        return nullptr;
      case ACT_CLEAR_ALARMS: _d.alarmCount = 0; return nullptr;
      case ACT_FACTORY: factoryReset(); return nullptr;
      case ACT_REBOOT: later(_rebootAt, 1500); return nullptr;
      case ACT_LEARN_START: return startLearning();
      case ACT_LEARN_CANCEL: _d.learnStep = -1; return nullptr;
      case ACT_ZONE_NAME: _feed.renameProbe((uint8_t)a, (uint8_t)b); return nullptr;
      case ACT_TEST: hardwareTest((uint8_t)a); return nullptr;
    }
    return "YAPILAMADI";
  }

private:
  static constexpr uint16_t KEY_BEEP_MS = 15;
  static constexpr unsigned long ENCODER_CAL_MS = 5000;
  static constexpr uint8_t POSES = 7; // centre, left, right, up, down, two free ones

  static void later(unsigned long &t, unsigned long ms) { t = millis() + ms; if (!t) t = 1; }
  static bool due(unsigned long &t, unsigned long now) {
    if (!t || (long)(now - t) < 0) return false;
    t = 0;
    return true;
  }

  void draw(unsigned long now) {
    LcdFrame f;
    _menu.render(f, now);
    lcdShow(f);
    g_robotState.setPanel(f, g_settings.on(SET_BACKLIGHT), g_settings.rev(), _d);
  }

  void runTimers(unsigned long now) {
    if (due(_rebootAt, now)) {
      robot.estop();
      settingsFlush();
      g_stats.save(now);
      ESP.restart();
    }
    if (due(_fanTestEnd, now)) applySetting(SET_FAN);
    if (due(_headTestEnd, now)) moveHead(_headBack[0], _headBack[1]);
    if (_d.learnStep >= 0 && (unsigned long)(now - _learnMs) >= MENU_LEARN_TIMEOUT_MS) {
      _d.learnStep = -1;
      toast("OGRETME IPTAL", "Eski tuslar duruyor");
    }
  }

  static void beep(uint16_t ms) {
#if BUZZER_ENABLED
    if (!g_song.isPlaying()) g_buzzer.beepOn(g_buzzerDefaultOut, g_buzzerFreqLoud, ms);
#endif
  }

  static void playSong(int i) {
#if BUZZER_ENABLED
    static const char *const NAMES[] = {"walle", "bb8", "bb8_1", "bb8_2", "bb8_3"}; // SONG_NAMES
    g_buzzer.stop();
    g_song.play(NAMES[i % 5], g_buzzerDefaultOut);
#endif
  }

  static const char *toggleLaser(uint8_t n) {
#if LASER_ENABLED
    if (robot.isEstopped()) return "ACIL STOP"; // never light a laser during an e-stop
    g_lasers.set(g_lasers.mask() ^ n);
#endif
    return nullptr;
  }

  // ---------- head ----------
  static const char *moveHead(int pan, int tilt) {
    if (robot.isEstopped()) return "ACIL STOP";
    robot.head((float)tilt, (float)pan);
    noteManualHeadCommand((float)pan, (float)tilt);
    return nullptr;
  }

  void defaultPoses() {
    static const uint8_t DEF[POSES][2] = {
      {POSE_STAND[0], POSE_STAND[1]}, {PAN_MAX, POSE_STAND[1]}, {PAN_MIN, POSE_STAND[1]},
      {POSE_STAND[0], TILT_MAX}, {POSE_STAND[0], TILT_MIN}, {POSE_STAND[0], POSE_STAND[1]}, {POSE_STAND[0], POSE_STAND[1]}};
    memcpy(_pose, DEF, sizeof(_pose));
  }
  void loadPoses() {
    defaultPoses();
    Preferences p;
    if (!p.begin(MENU_NVS, true)) return;
    if (p.getBytesLength("poses") == sizeof(_pose)) p.getBytes("poses", _pose, sizeof(_pose));
    p.end();
  }
  void savePose(uint8_t i) {
    _pose[i][0] = (uint8_t)lroundf(robot.servos.get(0));
    _pose[i][1] = (uint8_t)lroundf(robot.servos.get(1));
    Preferences p;
    if (!p.begin(MENU_NVS, false)) return;
    p.putBytes("poses", _pose, sizeof(_pose));
    p.end();
  }

  // Settings, head positions and probe names; calibrations and the taught remote stay.
  void factoryReset() {
    settingsReset();
    Preferences p;
    if (p.begin(MENU_NVS, false)) { p.clear(); p.end(); }
    defaultPoses();
  }

  // ---------- teaching a remote ----------
  const char *startLearning() {
#if IR_HW_ENABLED
    if (robot.isDriving()) return "ONCE ROBOTU DURDUR";
    _d.learnStep = 0;
    _learnMs = millis();
    return nullptr;
#else
    return "ALICI YOK";
#endif
  }

#if IR_HW_ENABLED
  void learn(uint32_t code) {
    for (int8_t i = 0; i < _d.learnStep; ++i) if (_learned[i] == code) return; // same key again
    _learned[_d.learnStep] = code;
    _learnMs = millis();
    beep(KEY_BEEP_MS);
    if (++_d.learnStep < IR_KEY_COUNT) return;
    g_irHw.saveCodes(_learned);
    _d.learnStep = -1;
    toast("KUMANDA OGRENILDI", "");
  }
  uint32_t _learned[IR_KEY_COUNT]{};
#endif

  // ---------- hardware test ----------
  void hardwareTest(uint8_t which) {
    char *r = _d.testResult;
    const size_t n = sizeof(_d.testResult);
    switch (which) {
      case 0: testLcd(r, n); break;
      case 1: g_statusLed.triggerTest(3000); snprintf(r, n, "RENKLER GECTI MI?"); break;
      case 2: beep(400); snprintf(r, n, g_settings.getInt(SET_SOUND_OUT) == 3 ? "SES AYARI: SESSIZ" : "SES DUYULDU MU?"); break;
      case 3:
        _headBack[0] = (int)lroundf(robot.servos.get(0));
        _headBack[1] = (int)lroundf(robot.servos.get(1));
        moveHead(_headBack[0] + (_headBack[0] > 90 ? -20 : 20), _headBack[1]);
        later(_headTestEnd, 900);
        snprintf(r, n, robot.servos.driverOk() ? "KAFA KIPIRDADI MI?" : "SERVO KARTI YOK");
        break;
      case 4: g_power.setFanDuty(100); later(_fanTestEnd, 4000); snprintf(r, n, "FAN DONUYOR MU?"); break;
      case 5:
        if (isnan(_d.cm)) snprintf(r, n, "YANKI YOK");
        else snprintf(r, n, "%d cm: TAMAM", (int)lroundf(_d.cm));
        break;
      default: snprintf(r, n, _d.imuOk ? "DENGE: TAMAM" : "DENGE SENSORU YOK"); break;
    }
  }

  // Every pixel on for a moment, then the page comes back.
  void testLcd(char *r, size_t n) {
#if LCD_ENABLED
    snprintf(r, n, g_lcd1Ok ? "KARELER DOLDU MU?" : "LCD YOK");
    if (g_lcd1Ok) g_lcd1.resync();
#else
    snprintf(r, n, "LCD YOK");
#endif
    char full[LCD_W + 1];
    memset(full, G_FULL[0], LCD_W);
    full[LCD_W] = '\0';
    const char *const p[LCD_H] = {full, full, full, full};
    _menu.showText(p, millis(), 1500);
  }

  MenuData _d;
  MenuFeed _feed;
  LcdMenu _menu;
  uint8_t _pose[POSES][2]{};
  int _headBack[2]{90, 90};
  bool _scanned{false};
  unsigned long _drawMs{0}, _resyncMs{0}, _learnMs{0}, _rebootAt{0}, _fanTestEnd{0}, _headTestEnd{0};
};

extern RobotMenu g_menu; // xMain.ino

// "menu_act": menu actions that have no command of their own, for the web cockpit. The reply is the
// LCD text when the robot refuses.
static inline bool menuActFrom(const String &name, MenuAct &out) {
  static const struct { const char *name; MenuAct act; } T[] = {
    {"pi_power", ACT_RAIL_PI}, {"laser", ACT_LASER}, {"head_preset", ACT_HEAD_PRESET}, {"head_save", ACT_HEAD_SAVE}, {"clear_stall", ACT_CLEAR_STALL}, {"cal_encoder", ACT_CAL_ENCODER},
    {"cal_imu", ACT_CAL_IMU}, {"cal_current", ACT_CAL_CURRENT}, {"cal_cancel", ACT_CAL_CANCEL}, {"setup_ap", ACT_SETUP_AP},
    {"clear_alarms", ACT_CLEAR_ALARMS}, {"factory", ACT_FACTORY}, {"reboot", ACT_REBOOT}, {"learn", ACT_LEARN_START}, {"learn_cancel", ACT_LEARN_CANCEL},
    {"probe_name", ACT_ZONE_NAME}, {"test", ACT_TEST}};
  for (const auto &e : T) if (name == e.name) { out = e.act; return true; }
  return false;
}

static inline void handleMenuAct(const String &line) {
  MenuAct act;
  if (!menuActFrom(Protocol::parseJsonStringAfter(line, F("\"act\":")), act)) { Protocol::sendErr(F("bad_act")); return; }
  const int a = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"a\":"), 0L), 0L, 255L);
  const int b = (int)constrain(Protocol::parseJsonLongAfter(line, F("\"b\":"), 0L), 0L, 255L);
  const char *why = g_menu.act(act, a, b);
  if (why) { Protocol::sendErr(String(why)); return; }
  if (act == ACT_LEARN_START) g_menu.open(PG_OGRET);
  Protocol::sendOk(F("menu_act"));
}

#endif // SENTRY_APP_MENU_BRIDGE_H
