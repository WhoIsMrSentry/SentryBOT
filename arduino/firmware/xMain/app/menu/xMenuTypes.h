// Everything the LCD menu shows (MenuData) and everything it can ask the robot to do (MenuHost).
// Plain C++: xMenuBridge.h connects it to the robot, tests/firmware_host to a fake one.
#ifndef SENTRY_APP_MENU_TYPES_H
#define SENTRY_APP_MENU_TYPES_H

#include "xMenuDraw.h"
#include "../xSettings.h"

static constexpr uint8_t MENU_ZONES = 8;     // temperature probes
static constexpr uint8_t MENU_ALARMS = 32;
static constexpr uint8_t MENU_CARDS = 3;
static constexpr uint8_t MENU_DEVICES = 14;  // I2C list
static constexpr uint8_t MENU_VOLT_POINTS = 20;

// Where a temperature probe is mounted: firmware name (telemetry) and LCD text.
struct ZoneName { const char *key; const char *lcd; };
static const ZoneName ZONE_NAMES[] = {
  {"body", "Govde"}, {"driver", "Surucu"}, {"right1", "Sag 1"}, {"right2", "Sag 2"}, {"left1", "Sol 1"},
  {"left2", "Sol 2"}, {"head", "Kafa"}, {"extra", "Ek"}, {"conv1", "Cevir 1"}, {"conv2", "Cevir 2"}};
static constexpr uint8_t ZONE_NAME_COUNT = sizeof(ZONE_NAMES) / sizeof(ZONE_NAMES[0]);

static const char *const SONG_NAMES[] = {"Wall-E", "BB-8", "BB-8 Neseli", "BB-8 Merak", "BB-8 Saskin"};
static const char *const CUTE_NAMES[] = {
  "Baglandi", "Koptu", "Dugme", "Mod 1", "Mod 2", "Mod 3", "Mutlu", "Kisa mutlu", "Cok mutlu", "Uzgun",
  "Saskin", "Oh-ooh", "Oh-ooh 2", "Sevgi", "Kafasi karisik", "Uyku", "Komik 1", "Komik 2", "Komik 3", "Zipla"};
static const char *const LEARN_KEYS[] = {
  "OK", "YUKARI", "ASAGI", "SOL", "SAG", "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "*", "#"};
static constexpr uint8_t LEARN_KEY_COUNT = sizeof(LEARN_KEYS) / sizeof(LEARN_KEYS[0]);
static const char *const TEST_NAMES[] = {"LCD", "LED", "Buzzer", "Kafa servo", "Fan", "Mesafe", "Denge"};
static constexpr uint8_t TEST_COUNT = sizeof(TEST_NAMES) / sizeof(TEST_NAMES[0]);

enum MenuSource : uint8_t { MSRC_NONE = 0, MSRC_ADAPTER, MSRC_BATTERY, MSRC_DC };

struct MenuAlarm {
  char time[6];  // "14:02"
  char text[15]; // ASCII
  char kind;     // 'e' stop, 'w' warning, 'i' info
};

struct MenuData {
  // time (hour < 0 = not known yet)
  int8_t hour = -1, minute = 0;
  uint32_t uptimeS = 0;
  // motion
  bool estop = false, estopButton = false;
  char estopWhy[21] = "";
  bool sit = false, driving = false;
  const char *driveLock = nullptr; // why the wheels cannot move (LCD text), null = they can
  float drive = 0, turn = 0;       // steps/s
  long pos[2] = {0, 0};
  float wantSps[2] = {0, 0}, realSps[2] = {0, 0};
  float pan = 90, tilt = 90;
  uint8_t laser = 0; // bit 0 / bit 1
  // sensors (NAN = no reading)
  float cm = NAN, pitch = 0, roll = 0;
  bool imuOk = false;
  float temps[MENU_ZONES] = {NAN, NAN, NAN, NAN, NAN, NAN, NAN, NAN};
  uint8_t zone[MENU_ZONES] = {0, 1, 2, 3, 4, 5, 6, 7}; // index into ZONE_NAMES
  bool probe[MENU_ZONES] = {};                         // a sensor sits in this slot
  char probeId[MENU_ZONES][13] = {};                   // short ROM
  char cards[MENU_CARDS][20] = {};
  float airC = NAN, airRh = NAN, airHpa = NAN, tofCm = NAN, heading = NAN;
  // power
  bool powerBoard = false;
  MenuSource source = MSRC_NONE;
  float soc = NAN, volts = NAN, ampIn = NAN, ampMotor = NAN, ampPi = NAN, amp5v = NAN;
  int tteMin = -1;
  float voltHist[MENU_VOLT_POINTS];
  bool railMotor = false, railPi = false;
  int piOffS = 0;
  bool fuseOk[3] = {true, true, true}; // head, Pi, motor
  uint8_t fan = 0; // %
  // network
  bool wifi = false, ap = false;
  char ssid[21] = "", ip[16] = "", host[21] = "";
  int rssi = 0;
  bool piAlive = false;
  float piAgeS = -1; // < 0 = never
  uint32_t piCommands = 0, piErrors = 0;
  // system
  char version[12] = "", bootReason[13] = "";
  float cpuC = NAN;
  uint32_t heapK = 0, psramK = 0, i2cErrors = 0;
  uint32_t totalS = 0, totalTurns = 0, stopCount = 0;
  float totalMeters = NAN; // unknown until the wheel diameter is configured
  uint8_t deviceCount = 0;
  char devices[MENU_DEVICES][20] = {};
  uint8_t alarmCount = 0;
  uint32_t alarmSeq = 0; // counts every alarm (the web page then reloads the list)
  MenuAlarm alarms[MENU_ALARMS] = {}; // newest first
  // jobs
  const char *job = nullptr; // running calibration ("DENGE KALIBRE"), null = none
  float jobProgress = 0;
  int8_t learnStep = -1; // IR teaching: key being asked, -1 = off
  char testResult[21] = "";

  MenuData() { for (float &v : voltHist) v = NAN; }
  float hottest() const {
    float m = NAN;
    for (float t : temps) if (!isnan(t) && (isnan(m) || t > m)) m = t;
    return m;
  }
};

enum MenuAct : uint8_t {
  ACT_ESTOP, ACT_REARM,
  ACT_DRIVE,       // a = -1/0/1 forward, b = -1/0/1 right; repeated while the key is held
  ACT_STOP,
  ACT_SIT, ACT_ZERO_POS,
  ACT_STEP,        // a = wheel, b = steps
  ACT_CLEAR_STALL,
  ACT_CAL_ENCODER, ACT_CAL_IMU, ACT_CAL_CURRENT, ACT_CAL_CANCEL,
  ACT_HEAD,        // a = pan, b = tilt
  ACT_HEAD_PRESET, ACT_HEAD_SAVE, // a = preset
  ACT_RAIL_MOTOR, ACT_RAIL_PI,    // toggle
  ACT_LASER,       // a = 1 or 2, toggle
  ACT_LED_TEST, ACT_SONG, ACT_CUTE,
  ACT_SETUP_AP, ACT_CLEAR_ALARMS, ACT_FACTORY, ACT_REBOOT,
  ACT_LEARN_START, ACT_LEARN_CANCEL,
  ACT_ZONE_NAME,   // a = probe, b = index into ZONE_NAMES
  ACT_TEST,        // a = test, result goes to MenuData::testResult
};

class MenuHost {
public:
  virtual ~MenuHost() {}
  // null = done, else a short LCD text (max 20 characters) saying why not
  virtual const char *act(MenuAct what, int a, int b) = 0;
  virtual void setting(SettingId id, float v, bool save) = 0; // save = false: only try it live
};

enum MenuPage : uint8_t {
  PG_HOME, PG_MAIN,
  PG_HAREKET, PG_SURUS, PG_MOTOR, PG_PID, PG_ENK,
  PG_KAFA, PG_KAFA_EL, PG_KONUM, PG_SINIR,
  PG_SENSOR, PG_MESAFE, PG_DENGE, PG_ISI, PG_RFID, PG_EK,
  PG_GUC, PG_PIL, PG_AKIM, PG_GRAFIK, PG_HAT, PG_SIGORTA, PG_PROFIL,
  PG_SES, PG_MELODI, PG_IFADE,
  PG_AG, PG_WIFI, PG_PI, PG_ADRES,
  PG_AYAR, PG_OGRET, PG_ADLAR,
  PG_TANI, PG_ALARM, PG_SISTEM, PG_I2C, PG_TEST, PG_KAL, PG_STAT,
  PG_COUNT
};

// Page names for "menu_goto" (Pi, web cockpit), in the order of MenuPage.
static const char *const PAGE_NAMES[PG_COUNT] = {
  "home", "main",
  "motion", "drive", "motor", "pid", "encoder",
  "servo", "head", "poses", "limits",
  "sensors", "ultra", "imu", "temps", "rfid", "extra",
  "power_menu", "power", "currents", "voltage", "rails", "fuses", "battery_profile",
  "sound", "songs", "expressions",
  "network", "wifi", "pi", "address",
  "settings", "learn", "probe_names",
  "diagnostics", "alerts", "system", "i2c", "test", "calibrate", "stats"};

static inline MenuPage menuPageFrom(const char *name) { // PG_COUNT = no such page
  if (strcmp(name, "laser") == 0) return PG_SES;
  for (uint8_t i = 0; i < PG_COUNT; ++i) if (strcmp(PAGE_NAMES[i], name) == 0) return (MenuPage)i;
  return PG_COUNT;
}

enum MenuKey : uint8_t {
  KEY_NONE = 0, KEY_0, KEY_1, KEY_2, KEY_3, KEY_4, KEY_5, KEY_6, KEY_7, KEY_8, KEY_9,
  KEY_STAR, KEY_HASH, KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT, KEY_OK
};

static inline MenuKey menuKeyFrom(const char *s) {
  if (s[0] >= '0' && s[0] <= '9' && !s[1]) return (MenuKey)(KEY_0 + (s[0] - '0'));
  static const struct { const char *n; MenuKey k; } NAMES[] = {
    {"*", KEY_STAR}, {"#", KEY_HASH}, {"UP", KEY_UP}, {"DOWN", KEY_DOWN}, {"LEFT", KEY_LEFT}, {"RIGHT", KEY_RIGHT}, {"OK", KEY_OK}};
  for (const auto &e : NAMES) if (strcmp(s, e.n) == 0) return e.k;
  return KEY_NONE;
}

#endif // SENTRY_APP_MENU_TYPES_H
