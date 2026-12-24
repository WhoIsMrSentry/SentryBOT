// The free-form pages of the LCD menu (gauges, big numbers, tables). Every row is centred.
#ifndef SENTRY_APP_MENU_PAGES_H
#define SENTRY_APP_MENU_PAGES_H

#include "xMenuTypes.h"

struct PageView {
  const MenuData &d;
  uint8_t sel;   // scroll offset / selected axis / step of this page
  uint32_t now;  // ms, for blinking
};

namespace Pages {
using namespace Draw;

static constexpr uint8_t SYSTEM_ROWS = 7;

static inline void clockText(const MenuData &d, char *o) {
  if (d.hour < 0) strcpy(o, "--:--");
  else snprintf(o, 6, "%02u:%02u", (unsigned)d.hour % 100, (unsigned)d.minute % 100);
}

static inline const char *stateText(const MenuData &d) {
  if (d.estop) return "ACIL STOP";
  if (d.driving) return "SURUYOR";
  return d.sit ? "OTURUYOR" : "HAZIR";
}

// ---------- home (three layouts) ----------
static inline void homeSummary(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char clk[6], a[12], b[12], g[24];
  clockText(d, clk);
  midf(f, 0, "%s  %s", stateText(d), clk);
  num(a, d.volts, 1);
  if (d.source == MSRC_BATTERY && !isnan(d.soc)) midf(f, 1, G_BAT "%s%3d%%", gauge(g, d.soc / 100, 9), (int)lroundf(d.soc));
  else if (!d.powerBoard) mid(f, 1, "GUC KARTI YOK");
  else midf(f, 1, "%s %sV", d.source == MSRC_ADAPTER ? "ADAPTOR" : d.source == MSRC_NONE ? "GIRIS" : "GUC KAYNAGI", a);
  char t[12];
  num(t, d.hottest(), 0);
  num(b, d.cm, 0);
  Buf r;
  int len = snprintf(r, sizeof(r), G_TMP "%s" G_DEG "C  " G_EYE "%scm  %sV", t, b, a);
  if (len > LCD_W) snprintf(r, sizeof(r), G_TMP "%s" G_DEG "C " G_EYE "%scm %sV", t, b, a);
  mid(f, 2, r);
  if (d.alarmCount) midf(f, 3, "OK:MENU  %u ALARM", d.alarmCount);
  else mid(f, 3, "OK:MENU  SORUN YOK");
}

static inline void homeFace(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  const bool blink = v.now % 4200 < 180;
  int gaze = 4 + (int)lroundf((d.pan - 90.0f) / 30.0f); // the eyes follow the head
  gaze = gaze < 0 ? 0 : (gaze > 8 ? 8 : gaze);
  const char *eye[3] = {G_ETL G_FULL G_FULL G_ETR, G_FULL G_FULL G_FULL G_FULL, G_EBL G_FULL G_FULL G_EBR};
  if (d.estop) eye[1] = "-XX-";
  for (uint8_t r = 0; r < 3; ++r) {
    f.blank(r);
    if ((blink || d.estop) && r != 1) continue;
    memcpy(f.row[r] + gaze, eye[r], 4);
    memcpy(f.row[r] + gaze + 8, eye[r], 4);
  }
  char clk[6];
  clockText(d, clk);
  mid(f, 3, d.estop ? "ACIL STOP" : clk);
}

static inline void homeClock(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char hh[4] = "--", mm[4] = "--", t[12];
  if (d.hour >= 0) {
    snprintf(hh, sizeof(hh), "%02u", (unsigned)d.hour % 100);
    snprintf(mm, sizeof(mm), "%02u", (unsigned)d.minute % 100);
  }
  mid(f, 0, stateText(d));
  for (uint8_t i = 0; i < 2; ++i) {
    Buf a, b;
    midf(f, 1 + i, "%s .. %s", big(a, hh, i), big(b, mm, i));
  }
  num(t, d.hottest(), 0);
  if (isnan(d.soc)) midf(f, 3, G_TMP "%s" G_DEG "C", t);
  else midf(f, 3, G_BAT "%d%%  " G_TMP "%s" G_DEG "C", (int)lroundf(d.soc), t);
}

// ---------- main menu: 2 x 4 icons, mirror-symmetric ----------
struct MainEntry { const char *label; const char *icon; MenuPage page; };
static const MainEntry MAIN[8] = {
  {"Hareket", G_MOVE, PG_HAREKET}, {"Ses/Isik", G_NOTE, PG_SES}, {"Kafa", G_HEAD, PG_KAFA}, {"Ag", G_NET, PG_AG},
  {"Sensor", G_EYE, PG_SENSOR}, {"Ayarlar", G_GEAR, PG_AYAR}, {"Guc", G_BOLT, PG_GUC}, {"Tanilama", G_DIAG, PG_TANI}};

static inline void mainMenu(const PageView &v, LcdFrame &f) {
  for (uint8_t r = 0; r < 4; ++r) {
    const MainEntry &l = MAIN[r * 2], &m = MAIN[r * 2 + 1];
    midf(f, r, "%s%s%-8s%8s%s%s", v.sel == r * 2 ? G_RIGHT : " ", l.icon, l.label, m.label, m.icon, v.sel == r * 2 + 1 ? G_LEFT : " ");
  }
}

// ---------- motion ----------
static inline void drive(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char x[14], g[24], c[12];
  if (d.driveLock) strcpy(x, "KILITLI");
  else snprintf(x, sizeof(x), "HIZ %d", g_settings.getInt(SET_SPEED));
  title(f, "SURUS", x);
  if (d.driveLock) mid(f, 1, d.driveLock);
  else if (d.drive > 0) mid(f, 1, G_UP "  ILERI  " G_UP);
  else if (d.drive < 0) mid(f, 1, G_DN "  GERI  " G_DN);
  else if (d.turn != 0) mid(f, 1, d.turn > 0 ? "SAGA DON " G_RIGHT : G_LEFT " SOLA DON");
  else mid(f, 1, "DURUYOR");
  midf(f, 2, "%s %scm", gauge(g, d.cm / 200, 10), num(c, d.cm, 0));
  mid(f, 3, "Birakinca durur");
}

static inline void motorTest(const PageView &v, LcdFrame &f) {
  title(f, "MOTOR TESTI", "50 adim");
  midf(f, 1, "SOL %7ld adim", v.d.pos[0]);
  midf(f, 2, "SAG %7ld adim", v.d.pos[1]);
  mid(f, 3, G_UP G_DN " SOL    SAG " G_LEFT G_RIGHT);
}

static inline void wheelSpeed(const PageView &v, LcdFrame &f) {
  mid(f, 0, "HIZ  HEDEF / OLCULEN");
  static const char *const N[2] = {"SOL", "SAG"};
  for (uint8_t i = 0; i < 2; ++i) midf(f, 1 + i, "%s%6ld /%6ld", N[i], lroundf(v.d.wantSps[i]), lroundf(v.d.realSps[i]));
  char g[24];
  mid(f, 3, gauge(g, fabsf(v.d.realSps[0]) / 2000, 18));
}

// ---------- head ----------
static inline void axisRow(LcdFrame &f, uint8_t r, bool on, const char *name, float deg, SettingId lo, SettingId hi) {
  char s[12];
  Buf b;
  const float a = g_settings.get(lo), z = g_settings.get(hi);
  snprintf(b, sizeof(b), "%-4s%s%4ld" G_DEG, name, slider(s, z > a ? (deg - a) / (z - a) : 0.5f, 9), lroundf(deg));
  selectable(f, r, on, b);
}

static inline void headManual(const PageView &v, LcdFrame &f) {
  title(f, "KAFA", v.d.estop ? "KILITLI" : "OK=ORTA");
  axisRow(f, 1, v.sel == 0, "PAN", v.d.pan, SET_PAN_LO, SET_PAN_HI);
  axisRow(f, 2, v.sel == 1, "TILT", v.d.tilt, SET_TILT_LO, SET_TILT_HI);
  mid(f, 3, G_LEFT G_RIGHT " ACI    EKSEN " G_UP G_DN);
}

// ---------- sensors ----------
static inline void distance(const PageView &v, LcdFrame &f) {
  const float cm = v.d.cm, limit = g_settings.get(SET_AVOID_CM);
  if (isnan(cm)) {
    mid(f, 0, "MESAFE cm");
    bigNumber(f, 1, "---");
    mid(f, 3, "YANKI YOK");
    return;
  }
  const bool near = cm < limit;
  char n[12], g[24];
  snprintf(n, sizeof(n), "%d", cm > 999 ? 999 : (int)lroundf(cm));
  mid(f, 0, near ? G_WARN " ENGEL " G_WARN : "MESAFE cm");
  bigNumber(f, 1, n);
  if (near) midf(f, 3, "SINIR %dcm", (int)limit);
  else mid(f, 3, gauge(g, cm / 200, 18));
}

static inline void balance(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  if (!d.imuOk) {
    title(f, "DENGE", "YOK");
    mid(f, 1, "Sensor bulunamadi");
    mid(f, 2, "Kabloyu kontrol et");
    return;
  }
  char s[12];
  title(f, "DENGE", fabsf(d.pitch) + fabsf(d.roll) < 6 ? "DUZ" : "EGIK");
  midf(f, 1, "ON  %s %+6.1f", slider(s, 0.5f + d.pitch / 40, 9, ':'), (double)d.pitch);
  midf(f, 2, "YAN %s %+6.1f", slider(s, 0.5f + d.roll / 40, 9, ':'), (double)d.roll);
  mid(f, 3, "OK=DUZ KABUL ET");
}

static inline uint8_t probeCount(const MenuData &d) {
  uint8_t n = 0;
  for (bool p : d.probe) n += p;
  return n;
}
static inline int probeAt(const MenuData &d, uint8_t nth) {
  for (uint8_t i = 0; i < MENU_ZONES; ++i) if (d.probe[i] && nth-- == 0) return i;
  return -1;
}

static inline void temperatures(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char t[12], x[18], g[24];
  snprintf(x, sizeof(x), "MAX %s" G_DEG "C", num(t, d.hottest(), 0));
  title(f, "SICAKLIK", x);
  if (probeCount(d) == 0) { mid(f, 2, "SENSOR YOK"); return; }
  for (uint8_t r = 0; r < 3; ++r) {
    int i = probeAt(d, v.sel + r);
    if (i < 0) break;
    midf(f, 1 + r, "%-7s%s%3s" G_DEG, ZONE_NAMES[d.zone[i] % ZONE_NAME_COUNT].lcd, gauge(g, d.temps[i] / 70, 5), num(t, d.temps[i], 0));
  }
}

static inline void cards(const PageView &v, LcdFrame &f) {
  mid(f, 0, "KART OKUYUCU");
  if (!v.d.cards[0][0]) { mid(f, 2, "KART OKUTULMADI"); return; }
  for (uint8_t i = 0; i < MENU_CARDS; ++i) mid(f, 1 + i, v.d.cards[i]);
}

static inline void extraSensors(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char a[12], b[12];
  mid(f, 0, "EK SENSORLER");
  if (isnan(d.airC)) mid(f, 1, "Hava: YOK");
  else if (isnan(d.airRh)) midf(f, 1, "%s" G_DEG "C  %shPa", num(a, d.airC, 1), num(b, d.airHpa, 0));
  else midf(f, 1, "%s" G_DEG "C %d%% %shPa", num(a, d.airC, 1), (int)lroundf(d.airRh), num(b, d.airHpa, 0));
  if (isnan(d.tofCm)) mid(f, 2, "Ek mesafe: YOK");
  else midf(f, 2, "Ek mesafe: %dcm", (int)lroundf(d.tofCm));
  if (isnan(d.heading)) mid(f, 3, "Pusula: YOK");
  else midf(f, 3, "Pusula: %d" G_DEG, (int)lroundf(d.heading));
}

// ---------- power ----------
static inline void battery(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char a[12], g[24], n[12];
  num(a, d.volts, 1);
  if (d.source != MSRC_BATTERY || isnan(d.soc)) {
    title(f, "PIL", "YOK");
    mid(f, 1, !d.powerBoard ? "Guc karti yok" : d.source == MSRC_ADAPTER ? "Adaptorle calisiyor" : "Pil taninmadi");
    midf(f, 2, "Giris %sV", a);
    mid(f, 3, d.source == MSRC_DC ? "Pil profilini sec" : "");
    return;
  }
  if (d.tteMin >= 0) midf(f, 0, "PIL %% %sV %ds%02ddk", a, d.tteMin / 60 > 99 ? 99 : d.tteMin / 60, d.tteMin % 60);
  else midf(f, 0, "PIL %%  %sV", a);
  snprintf(n, sizeof(n), "%d", (int)lroundf(clamp01(d.soc / 100) * 100));
  bigNumber(f, 1, n);
  mid(f, 3, gauge(g, d.soc / 100, 18));
}

static inline void currents(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char t[12], x[18], g[24];
  snprintf(x, sizeof(x), "TOPLAM %sA", num(t, d.ampIn, 1));
  title(f, "AKIM", x);
  const struct { const char *n; float v, max; } R[3] = {{"MOTOR", d.ampMotor, 8}, {"PI", d.ampPi, 5}, {"5V", d.amp5v, 5}};
  for (uint8_t i = 0; i < 3; ++i) midf(f, 1 + i, "%-5s%s%4sA", R[i].n, gauge(g, fabsf(R[i].v) / R[i].max, 6), num(t, R[i].v, 1));
}

static inline void voltageGraph(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char t[12], x[14];
  snprintf(x, sizeof(x), "%sV", num(t, d.volts, 1));
  title(f, "VOLTAJ", x);
  float lo = NAN, hi = NAN;
  for (float p : d.voltHist) {
    if (isnan(p)) continue;
    if (isnan(lo) || p < lo) lo = p;
    if (isnan(hi) || p > hi) hi = p;
  }
  if (isnan(lo)) { mid(f, 2, "HENUZ KAYIT YOK"); return; }
  const float room = hi - lo < 0.6f ? (0.6f - (hi - lo)) / 2 + 0.1f : 0.1f; // small noise stays small
  graph(f, 1, d.voltHist, MENU_VOLT_POINTS, lo - room, hi + room);
  mid(f, 3, "SON 10 DAKIKA");
}

static inline void fuses(const PageView &v, LcdFrame &f) {
  static const char *const N[3] = {"Kafa", "Pi", "Motor"};
  mid(f, 0, "SIGORTALAR");
  for (uint8_t i = 0; i < 3; ++i) {
    if (!v.d.powerBoard) midf(f, 1 + i, "%s: ?", N[i]);
    else if (v.d.fuseOk[i]) midf(f, 1 + i, "%s: SAGLAM", N[i]);
    else midf(f, 1 + i, G_WARN "%s: ATMIS" G_WARN, N[i]);
  }
}

// ---------- network ----------
static inline void wifi(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  title(f, "WI-FI", d.wifi ? "BAGLI" : d.ap ? "KURULUM AGI" : "YOK");
  if (!d.wifi && !d.ap) { mid(f, 2, "Baglanti araniyor"); return; }
  mid(f, 1, d.ssid);
  mid(f, 2, d.ip);
  char g[24];
  if (d.wifi) midf(f, 3, "%s %ddB", gauge(g, (d.rssi + 90) / 50.0f, 8), d.rssi);
  else mid(f, 3, "Telefonla baglan");
}

static inline void raspberry(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  title(f, "RASPBERRY PI", d.piAlive ? "BAGLI" : "YOK");
  if (d.piAgeS < 0) mid(f, 1, "Hic haber gelmedi");
  else if (d.piAgeS < 100) midf(f, 1, "Son haber: %.1f sn", (double)d.piAgeS);
  else midf(f, 1, "Son haber: %ld dk", lroundf(d.piAgeS / 60));
  midf(f, 2, "Komut: %lu", (unsigned long)d.piCommands);
  midf(f, 3, "Hatali: %lu", (unsigned long)d.piErrors);
}

static inline void webAddress(const PageView &v, LcdFrame &f) {
  mid(f, 0, "TARAYICIYA YAZ");
  mid(f, 1, v.d.wifi ? v.d.host : "192.168.4.1");
  if (v.d.wifi) midf(f, 2, "%s", v.d.ip);
  else mid(f, 2, "(kurulum aginda)");
  mid(f, 3, v.d.powerBoard ? "QR: guc karti OLED" : "Port 80 veya 8080");
}

// ---------- settings ----------
static inline void learnRemote(const PageView &v, LcdFrame &f) {
  const int n = v.d.learnStep < 0 ? 0 : v.d.learnStep;
  char x[8], g[24];
  snprintf(x, sizeof(x), "%d/%d", n + 1, LEARN_KEY_COUNT);
  title(f, "KUMANDA OGRET", x);
  mid(f, 1, "Bu tusa bas:");
  midf(f, 2, "> %s <", LEARN_KEYS[n % LEARN_KEY_COUNT]);
  mid(f, 3, gauge(g, (float)n / LEARN_KEY_COUNT, 18));
}

static inline void probeNames(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  const uint8_t n = probeCount(d);
  char x[10], t[12];
  Buf b;
  if (n == 0) { title(f, "SENSOR ADLARI", "0"); mid(f, 2, "SENSOR YOK"); return; }
  const int i = probeAt(d, v.sel < n ? v.sel : n - 1);
  snprintf(x, sizeof(x), "%u/%u", (v.sel < n ? v.sel : n - 1) + 1u, n);
  title(f, "SENSOR ADLARI", x);
  mid(f, 1, d.probeId[i]);
  snprintf(b, sizeof(b), "Yer <%s>", ZONE_NAMES[d.zone[i] % ZONE_NAME_COUNT].lcd);
  selectable(f, 2, true, b);
  midf(f, 3, "Su an %s" G_DEG "C", num(t, d.temps[i], 1));
}

// ---------- diagnostics ----------
static inline void alarms(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  char x[8];
  snprintf(x, sizeof(x), "%u/%u", v.sel + 1u, d.alarmCount);
  title(f, "ALARMLAR", d.alarmCount ? x : "TEMIZ");
  if (!d.alarmCount) { mid(f, 2, "Sorun yok"); return; }
  for (uint8_t i = 0; i < 3 && v.sel + i < d.alarmCount; ++i) {
    const MenuAlarm &a = d.alarms[v.sel + i];
    midf(f, 1 + i, "%s %s", a.time, a.text);
  }
}

static inline void systemRow(const MenuData &d, uint8_t i, char *o, size_t n) {
  char t[12];
  switch (i) {
    case 0: snprintf(o, n, "Surum: %s", d.version[0] ? d.version : "?"); break;
    case 1: snprintf(o, n, "Calisma: %lus %02ludk", (unsigned long)(d.uptimeS / 3600 % 10000), (unsigned long)(d.uptimeS / 60 % 60)); break;
    case 2: snprintf(o, n, "Islemci: %s" G_DEG "C", num(t, d.cpuC, 0)); break;
    case 3: snprintf(o, n, "Bos bellek: %luK", (unsigned long)d.heapK); break;
    case 4: snprintf(o, n, "Bos PSRAM: %luK", (unsigned long)d.psramK); break;
    case 5: snprintf(o, n, "Acilis: %s", d.bootReason); break;
    default: snprintf(o, n, "I2C hatasi: %lu", (unsigned long)(d.i2cErrors > 9999999 ? 9999999 : d.i2cErrors)); break;
  }
}

static inline void systemInfo(const PageView &v, LcdFrame &f) {
  char x[12];
  snprintf(x, sizeof(x), "%u-%u/%u", v.sel + 1u, v.sel + 3u, SYSTEM_ROWS);
  title(f, "SISTEM", x);
  for (uint8_t i = 0; i < 3; ++i) {
    Buf b;
    systemRow(v.d, v.sel + i, b, sizeof(b));
    mid(f, 1 + i, b);
  }
}

static inline void i2cDevices(const PageView &v, LcdFrame &f) {
  char x[6];
  snprintf(x, sizeof(x), "%u", v.d.deviceCount);
  title(f, "I2C CIHAZLARI", x);
  if (!v.d.deviceCount) { mid(f, 2, "Araniyor..."); return; }
  for (uint8_t i = 0; i < 3 && v.sel + i < v.d.deviceCount; ++i) mid(f, 1 + i, v.d.devices[v.sel + i]);
}

static inline void hardwareTest(const PageView &v, LcdFrame &f) {
  char x[8];
  snprintf(x, sizeof(x), "%u/%u", v.sel + 1u, TEST_COUNT);
  title(f, "DONANIM TESTI", x);
  mid(f, 1, v.d.testResult);
  selectable(f, 2, true, TEST_NAMES[v.sel % TEST_COUNT]);
  mid(f, 3, "OK=DENE   #=CIK");
}

static inline void statistics(const PageView &v, LcdFrame &f) {
  const MenuData &d = v.d;
  mid(f, 0, "ISTATISTIK");
  midf(f, 1, "Calisma: %lus %02ludk", (unsigned long)(d.totalS / 3600 % 100000), (unsigned long)(d.totalS / 60 % 60));
  if (isnan(d.totalMeters)) midf(f, 2, "Teker: %lu tur", (unsigned long)d.totalTurns);
  else if (d.totalMeters < 1000) midf(f, 2, "Yol: %.0f m", (double)d.totalMeters);
  else midf(f, 2, "Yol: %.1f km", d.totalMeters / 1000.0);
  midf(f, 3, "Acil stop: %lu kez", (unsigned long)(d.stopCount % 100000));
}

// ---------- full-screen overlays ----------
static inline void emergency(const PageView &v, LcdFrame &f) {
  const char *flash = v.now % 1000 < 500 ? G_FULL G_FULL G_FULL G_FULL : "    ";
  midf(f, 0, "%s ACIL  STOP %s", flash, flash);
  mid(f, 1, v.d.estopWhy[0] ? v.d.estopWhy : "KUMANDA");
  mid(f, 2, v.d.estopButton ? "Dugme basili" : "Her sey durdu");
  mid(f, 3, v.d.estopButton ? "Dugmeyi birak" : "OK=ROBOTU KUR");
}

static inline void job(const PageView &v, LcdFrame &f) {
  char g[24];
  mid(f, 0, v.d.job);
  mid(f, 1, "Lutfen bekle");
  mid(f, 2, gauge(g, v.d.jobProgress, 18));
  midf(f, 3, "%%%d   #=IPTAL", (int)lroundf(clamp01(v.d.jobProgress) * 100));
}

static inline void question(const char *a, const char *b, LcdFrame &f) {
  mid(f, 0, a);
  mid(f, 1, b);
  mid(f, 2, "Emin misin?");
  mid(f, 3, "OK=EVET   #=VAZGEC");
}

// Boot progress: "Guc karti: TAMAM"
static inline void boot(LcdFrame &f, float progress, const char *line, const char *next) {
  char g[24];
  mid(f, 0, "SENTRYBOT V5");
  mid(f, 1, gauge(g, progress, 18));
  mid(f, 2, line);
  mid(f, 3, next);
}

// False when the page is a list.
static inline bool render(MenuPage p, const PageView &v, LcdFrame &f) {
  switch (p) {
    case PG_HOME:
      if (g_settings.getInt(SET_HOME) == 1) homeFace(v, f);
      else if (g_settings.getInt(SET_HOME) == 2) homeClock(v, f);
      else homeSummary(v, f);
      return true;
    case PG_MAIN: mainMenu(v, f); return true;
    case PG_SURUS: drive(v, f); return true;
    case PG_MOTOR: motorTest(v, f); return true;
    case PG_ENK: wheelSpeed(v, f); return true;
    case PG_KAFA_EL: headManual(v, f); return true;
    case PG_MESAFE: distance(v, f); return true;
    case PG_DENGE: balance(v, f); return true;
    case PG_ISI: temperatures(v, f); return true;
    case PG_RFID: cards(v, f); return true;
    case PG_EK: extraSensors(v, f); return true;
    case PG_PIL: battery(v, f); return true;
    case PG_AKIM: currents(v, f); return true;
    case PG_GRAFIK: voltageGraph(v, f); return true;
    case PG_SIGORTA: fuses(v, f); return true;
    case PG_WIFI: wifi(v, f); return true;
    case PG_PI: raspberry(v, f); return true;
    case PG_ADRES: webAddress(v, f); return true;
    case PG_OGRET: learnRemote(v, f); return true;
    case PG_ADLAR: probeNames(v, f); return true;
    case PG_ALARM: alarms(v, f); return true;
    case PG_SISTEM: systemInfo(v, f); return true;
    case PG_I2C: i2cDevices(v, f); return true;
    case PG_TEST: hardwareTest(v, f); return true;
    case PG_STAT: statistics(v, f); return true;
    default: return false;
  }
}

} // namespace Pages

#endif // SENTRY_APP_MENU_PAGES_H
