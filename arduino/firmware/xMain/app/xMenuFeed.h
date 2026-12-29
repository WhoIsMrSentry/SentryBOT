// Fills MenuData (what the LCD pages show) from the robot; also keeps the alarm list, the card
// history, the voltage graph and the names of the temperature probes.
#ifndef SENTRY_APP_MENU_FEED_H
#define SENTRY_APP_MENU_FEED_H

#include <Arduino.h>
#include <Preferences.h>
#include <esp_system.h>
#include "menu/xMenuText.h"
#include "menu/xMenuTypes.h"
#include "xClock.h"
#include "xLifeStats.h"
#include "xMotion.h"
#include "xPowerManager.h"
#include "../net/xRobotState.h"
#include "../peripherals/xI2cScan.h"
#include "../peripherals/xSpareSensors.h"
#include "../xPeripherals.h"

extern Robot robot;
extern RobotState g_robotState;
extern LifeStats g_stats;
extern const char *g_estopReason;
extern unsigned long lastHeartbeatMs;
extern bool g_linkAlive;
extern bool g_linkEverAlive;
bool estopButtonPressed();    // xMain.ino
float encoderCalProgress();   // < 0 = not running
#if ULTRA_ENABLED
extern float g_ultraCm;
#endif
#if LASER_ENABLED
extern LaserPair g_lasers;
#endif
#if DS18_ENABLED
extern Ds18b20Manager g_ds18;
#endif

static const char MENU_NVS[] = "sentrymenu"; // head positions "poses", probe names "z<rom>"

// ---------- robot codes -> LCD texts ----------
struct CodeText { const char *code, *lcd, *alarm; };

static inline const CodeText *findCode(const CodeText *t, size_t n, const char *code) {
  for (size_t i = 0; i < n; ++i) if (strcmp(t[i].code, code) == 0) return &t[i];
  return nullptr;
}

// Why the robot stopped: full-screen text and alarm-list text (14 characters).
static inline const CodeText &estopText(const char *reason) {
  static const CodeText T[] = {
    {"", "KOMUT", "DUR: komut"},
    {"ir", "KUMANDA", "DUR: kumanda"},
    {"web", "WEB", "DUR: web"},
    {"cmd", "RASPBERRY PI", "DUR: Pi"},
    {"button", "DUGME", "DUR: dugme"},
    {"tilt", "DEVRILME", "DUR: devrilme"},
    {"hb_timeout", "PI BAGLANTISI KOPTU", "DUR: baglanti"},
    {"motor_rail_off", "MOTOR GUCU KESIK", "DUR: motor guc"},
    {"battery_low", "PIL BITTI", "DUR: pil bitti"},
    {"update", "GUNCELLEME", "DUR: guncelle"}};
  const CodeText *t = findCode(T, sizeof(T) / sizeof(T[0]), reason);
  return t ? *t : T[0];
}

// Refusal codes of the motion gate and the power manager.
static inline const char *refusalText(const char *code) {
  static const CodeText T[] = {
    {"estopped", "ACIL STOP", ""},
    {"not_in_sit_mode", "ONCE OTUR MODU", ""},
    {"motor_rail_off", "MOTOR GUCU KAPALI", ""},
    {"motor_fuse_blown", "MOTOR SIGORTASI ATTI", ""},
    {"avoiding_obstacle", "ENGELDEN KACIYOR", ""},
    {"pcf_missing", "GUC KARTI YOK", ""},
    {"ads_missing", "AKIM OLCUMU YOK", ""},
    {"battery_low_latched", "PIL BITTI: SARJ ET", ""},
    {"pi_running", "PI ZATEN ACIK", ""},
    {"busy_driving", "ONCE ROBOTU DURDUR", ""},
    {"zero_out_of_range", "AKIM SIFIR DEGIL", ""}};
  if (!code) return nullptr;
  const CodeText *t = findCode(T, sizeof(T) / sizeof(T[0]), code);
  return t ? t->lcd : "YAPILAMADI";
}

static inline const char *bootReasonText() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:   return "Normal";
    case ESP_RST_SW:        return "Yazilim";
    case ESP_RST_PANIC:     return "Cokme";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:       return "Donma";
    case ESP_RST_BROWNOUT:  return "Dusuk volt";
    case ESP_RST_DEEPSLEEP: return "Uyku";
    case ESP_RST_USB:       return "USB";
    default:                return "Diger";
  }
}

static inline const char *deviceText(const char *name) {
  static const CodeText T[] = {
    {"pdb_pcf8574", "Guc anahtari", ""}, {"pdb_ads1115", "Akim olcer", ""}, {"pdb_oled", "OLED ekran", ""},
    {"mpu6050", "Denge", ""}, {"pca9685", "Kafa servo", ""}, {"lcd", "LCD ekran", ""}, {"vl53l0x", "Ek mesafe", ""},
    {"qmc5883l", "Pusula", ""}, {"bme280", "Hava BME280", ""}, {"bmp280", "Hava BMP280", ""}};
  if (!name) return "Taninmadi";
  const CodeText *t = findCode(T, sizeof(T) / sizeof(T[0]), name);
  return t ? t->lcd : name;
}

class MenuFeed {
public:
  explicit MenuFeed(MenuData &data) : d(data) {}

  // After every driver has started (the probes must be known).
  void begin() {
    strlcpy(d.version, ROBOT_FW_VERSION, sizeof(d.version));
    strlcpy(d.bootReason, bootReasonText(), sizeof(d.bootReason));
    snprintf(d.host, sizeof(d.host), "%s.local", MDNS_HOSTNAME);
    loadProbes();
  }

  void tick(unsigned long now) {
    motion();
    power();
    sensors();
    d.job = nullptr;
    const float enc = encoderCalProgress();
    if (enc >= 0.0f) { d.job = "ENKODER KALIBRE"; d.jobProgress = enc; }
    else if (robot.imu.calState() == Imu::CAL_RUNNING) { d.job = "DENGE KALIBRE"; d.jobProgress = robot.imu.calProgress(); }
    if ((unsigned long)(now - _slowMs) < 1000UL) return;
    _slowMs = now;
    slow(now);
  }

  void alarm(const char *text, char kind) {
    MenuAlarm &top = d.alarms[0];
    if (d.alarmCount && strncmp(top.text, text, sizeof(top.text) - 1) == 0) { Clock::text(top.time); return; } // still the same
    memmove(&d.alarms[1], &d.alarms[0], sizeof(MenuAlarm) * (MENU_ALARMS - 1));
    if (d.alarmCount < MENU_ALARMS) ++d.alarmCount;
    ++d.alarmSeq;
    Clock::text(top.time);
    strlcpy(top.text, text, sizeof(top.text));
    top.kind = kind;
  }

  void card(const char *uid) {
    memmove(&d.cards[1], &d.cards[0], sizeof(d.cards[0]) * (MENU_CARDS - 1));
    const size_t len = strlen(uid);
    char t[6];
    Clock::text(t);
    snprintf(d.cards[0], sizeof(d.cards[0]), "%s %s", t, len > 13 ? uid + len - 13 : uid);
  }

  // ~25 ms of bus traffic: only when the I2C page opens.
  void scanBus() {
    d.deviceCount = 0;
    for (uint8_t a = I2cScan::FIRST; a <= I2cScan::LAST && d.deviceCount < MENU_DEVICES; ++a) {
      if (!Protocol::i2cProbe(a)) continue;
      snprintf(d.devices[d.deviceCount++], sizeof(d.devices[0]), "0x%02X %s", a, deviceText(I2cScan::identify(a)));
    }
  }

  void renameProbe(uint8_t slot, uint8_t zone) {
    if (slot >= MENU_ZONES || zone >= ZONE_NAME_COUNT || !d.probe[slot]) return;
    d.zone[slot] = zone;
#if DS18_ENABLED
    g_ds18.rename(slot, ZONE_NAMES[zone].key);
    char key[16];
    probeKey(slot, key);
    Preferences p;
    if (!p.begin(MENU_NVS, false)) return;
    p.putUChar(key, zone);
    p.end();
#endif
  }

private:
  void motion() {
    d.estop = robot.isEstopped();
    d.estopButton = estopButtonPressed();
    strlcpy(d.estopWhy, estopText(g_estopReason).lcd, sizeof(d.estopWhy));
    d.sit = robot.getMode() == MODE_SKATE;
    d.driving = robot.isDriving();
    d.driveLock = refusalText(wheelGate());
    d.drive = robot.getDriveCmd();
    d.turn = robot.getTurnCmd();
    d.pos[0] = robot.steppers.pos1();
    d.pos[1] = robot.steppers.pos2();
    for (uint8_t i = 0; i < 2; ++i) {
      d.wantSps[i] = robot.steppers.getPidTarget(i);
      d.realSps[i] = robot.steppers.getMeasuredSpeed(i);
    }
    d.pan = robot.servos.get(0);
    d.tilt = robot.servos.get(1);
#if LASER_ENABLED
    d.laser = g_lasers.mask();
#endif
  }

  void power() {
    const PowerSnapshot &s = g_power.snapshot();
    d.powerBoard = s.ads_ok || s.pcf_ok;
    d.source = !s.valid ? MSRC_NONE : s.src == PWR_SRC_BATTERY ? MSRC_BATTERY : s.src == PWR_SRC_ADAPTER ? MSRC_ADAPTER : s.src == PWR_SRC_DC ? MSRC_DC : MSRC_NONE;
    d.soc = (s.src == PWR_SRC_BATTERY && s.soc_valid) ? s.soc : NAN;
    d.volts = s.valid ? s.v_in : NAN;
    d.ampIn = s.i_in;
    d.ampMotor = s.i_motor;
    d.ampPi = s.i_pi;
    d.amp5v = s.i_5v;
    d.tteMin = isnan(s.tte_min) ? -1 : (int)lroundf(min(s.tte_min, 9999.0f));
    d.railMotor = s.rail_motor;
    d.railPi = s.rail_pi;
    d.piOffS = (int)((s.pi_off_in_ms + 999) / 1000);
    d.fan = s.fan_duty;
    d.fuseOk[0] = !powerFaultActive(s, PWR_FAULT_HEAD_FUSE);
    d.fuseOk[1] = !powerFaultActive(s, PWR_FAULT_PI_FUSE);
    d.fuseOk[2] = !powerFaultActive(s, PWR_FAULT_MOTOR_FUSE);
  }

  void sensors() {
    const SpareReadings &x = g_spare.get();
    d.airC = x.airC;
    d.airRh = x.airRh;
    d.airHpa = x.airHpa;
    d.tofCm = x.tofCm;
    d.heading = x.heading;
#if ULTRA_ENABLED
    d.cm = g_ultraCm;
#endif
    d.imuOk = robot.imu.isReady();
    d.pitch = robot.imu.getPitch();
    d.roll = robot.imu.getRoll();
#if DS18_ENABLED
    for (uint8_t i = 0; i < MENU_ZONES && i < DS18_SENSOR_COUNT; ++i) d.temps[i] = g_ds18.tempC(i);
#endif
  }

  void slow(unsigned long now) {
    d.uptimeS = now / 1000;
    Clock::hm(d.hour, d.minute);
    RobotState::Net n = g_robotState.net();
    d.wifi = n.wifi;
    d.ap = n.ap;
    d.rssi = n.rssi;
    strlcpy(d.ip, n.ip, sizeof(d.ip));
    LcdText::ascii(n.wifi ? WIFI_SSID : WIFI_AP_SSID, d.ssid, sizeof(d.ssid));
    d.piCommands = n.requests;
    d.piErrors = n.errors;
    d.piAlive = g_linkAlive;
    d.piAgeS = g_linkEverAlive ? (float)(now - lastHeartbeatMs) / 1000.0f : -1.0f;
    d.cpuC = temperatureRead();
    d.heapK = ESP.getFreeHeap() / 1024;
    d.psramK = ESP.getFreePsram() / 1024;
    d.i2cErrors = Protocol::getI2cErrorCount();
    d.totalS = g_stats.seconds();
    d.totalTurns = g_stats.turns();
    d.totalMeters = g_stats.meters();
    d.stopCount = g_stats.stops();
    if (_historyMs && (unsigned long)(now - _historyMs) < VOLT_POINT_MS) return;
    if (isnan(d.volts)) return;
    _historyMs = now;
    memmove(&d.voltHist[0], &d.voltHist[1], sizeof(float) * (MENU_VOLT_POINTS - 1));
    d.voltHist[MENU_VOLT_POINTS - 1] = d.volts;
  }

  // The user's names (by ROM) win over the built-in slot names.
  void loadProbes() {
#if DS18_ENABLED
    Preferences p;
    const bool saved = p.begin(MENU_NVS, true);
    for (uint8_t i = 0; i < MENU_ZONES && i < DS18_SENSOR_COUNT; ++i) {
      d.probe[i] = g_ds18.present(i);
      if (!d.probe[i]) continue;
      char key[16];
      probeKey(i, key);
      strlcpy(d.probeId[i], key + 1, sizeof(d.probeId[i]));
      d.zone[i] = zoneOf(g_ds18.name(i));
      if (saved && p.isKey(key)) {
        d.zone[i] = p.getUChar(key) % ZONE_NAME_COUNT;
        g_ds18.rename(i, ZONE_NAMES[d.zone[i]].key);
      }
    }
    if (saved) p.end();
#endif
  }

  static uint8_t zoneOf(const char *name) {
    for (uint8_t z = 0; z < ZONE_NAME_COUNT; ++z) if (strcasecmp(ZONE_NAMES[z].key, name) == 0) return z;
    return 7; // "Ek"
  }

#if DS18_ENABLED
  // "z" + the 12 serial digits of the ROM (NVS keys are at most 15 characters)
  static void probeKey(uint8_t slot, char out[16]) {
    char rom[17];
    g_ds18.rom(slot, rom);
    snprintf(out, 16, "z%.12s", rom + 2);
  }
#endif

  static constexpr unsigned long VOLT_POINT_MS = 30000; // 20 points = the last 10 minutes

  MenuData &d;
  unsigned long _slowMs{0}, _historyMs{0};
};

#endif // SENTRY_APP_MENU_FEED_H
