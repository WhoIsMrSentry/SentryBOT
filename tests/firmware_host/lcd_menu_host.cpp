// Renders every LCD page on the PC with ordinary, extreme and missing data, and walks through the
// key handling. Run by tests/modules/arduino_serial/test_lcd_menu.py ("--dump" prints the frames).
#include <stdio.h>
#include <set>
#include <string>
#include <vector>
#include "app/menu/xMenu.h"
#include "app/menu/xMenuText.h"

Settings g_settings;

struct FakeRobot : MenuHost {
  MenuData d;
  std::vector<std::string> log;
  const char *refuse = nullptr;
  int saves = 0;

  const char *act(MenuAct what, int a, int b) override {
    char line[40];
    snprintf(line, sizeof(line), "%d:%d:%d", (int)what, a, b);
    log.push_back(line);
    if (refuse) return refuse;
    switch (what) {
      case ACT_ESTOP: d.estop = true; strcpy(d.estopWhy, "KUMANDA"); break;
      case ACT_REARM: if (d.estopButton) return "DUGME BASILI"; d.estop = false; break;
      case ACT_LASER: d.laser ^= (uint8_t)a; break;
      case ACT_RAIL_MOTOR: d.railMotor = !d.railMotor; break;
      case ACT_LEARN_START: d.learnStep = 0; break;
      case ACT_LEARN_CANCEL: d.learnStep = -1; break;
      case ACT_CAL_IMU: d.job = "DENGE KALIBRE"; break;
      case ACT_CAL_CANCEL: d.job = nullptr; break;
      case ACT_CLEAR_ALARMS: d.alarmCount = 0; break;
      default: break;
    }
    return nullptr;
  }
  void setting(SettingId id, float v, bool save) override { g_settings.put(id, v); saves += save; }
  bool did(MenuAct a) const {
    std::string p = std::to_string((int)a) + ":";
    for (auto &l : log) if (l.compare(0, p.size(), p) == 0) return true;
    return false;
  }
};

static int g_bad = 0, g_renders = 0;
static bool g_dump = false;

#define CHECK(c) do { if (!(c)) { ++g_bad; printf("FAIL line %d: %s\n", __LINE__, #c); } } while (0)

static std::string text(const LcdFrame &f, int r) {
  std::string s;
  for (int c = 0; c < LCD_W; ++c) { unsigned char ch = (unsigned char)f.row[r][c]; s += ch >= 0x80 ? '#' : (char)ch; }
  return s;
}

static void complain(const char *what, const char *name, const LcdFrame &f, int r) {
  ++g_bad;
  printf("FAIL %s: %s row %d |%s|\n", what, name, r, text(f, r).c_str());
}

// Every row: exactly 20 cells, centred (left and right rest differ by at most 1), at most 8 glyphs.
static void inspect(const char *name, const LcdFrame &f, bool centred = true) {
  ++g_renders;
  std::set<unsigned char> glyphs;
  for (int r = 0; r < LCD_H; ++r) {
    if (strlen(f.row[r]) != LCD_W) complain("length", name, f, r);
    int first = -1, last = -1;
    for (int c = 0; c < LCD_W; ++c) {
      unsigned char ch = (unsigned char)f.row[r][c];
      if (ch != ' ') { if (first < 0) first = c; last = c; }
      if (ch >= LCD_GLYPH_FIRST && ch < LCD_GLYPH_FIRST + LCD_GLYPH_COUNT) glyphs.insert(ch);
      else if (ch < 0x20 || (ch >= 0x80 && ch != 0xff && ch != 0xdf)) complain("character", name, f, r);
    }
    int rest = first < 0 ? 0 : first - (LCD_W - 1 - last);
    if (centred && (rest > 1 || rest < -1)) complain("not centred", name, f, r);
  }
  if (glyphs.size() > 8) { ++g_bad; printf("FAIL %s uses %zu glyphs\n", name, glyphs.size()); }
  if (Draw::g_overflow) { complain("text cut", name, f, 0); Draw::g_overflow = 0; }
  if (g_dump) {
    printf("%s ", name);
    for (int r = 0; r < LCD_H; ++r) for (int c = 0; c < LCD_W; ++c) printf("%02x", (unsigned char)f.row[r][c]);
    printf("\n");
  }
}

static void fillTypical(MenuData &d) {
  d.hour = 14; d.minute = 5; d.uptimeS = 7440; d.railMotor = d.railPi = d.powerBoard = true;
  d.cm = 84; d.pitch = 2.1f; d.roll = -1.4f; d.imuOk = true; d.pan = 92; d.tilt = 104;
  const float t[8] = {34.2f, 41.5f, 38.1f, 37.6f, 29.9f, 31, 46.3f, 44.8f};
  for (int i = 0; i < 8; ++i) { d.temps[i] = t[i]; d.probe[i] = true; strcpy(d.probeId[i], "28FF64..A1"); }
  d.zone[6] = 8; d.zone[7] = 9;
  strcpy(d.cards[0], "04:A3:1F:9C  13:52"); strcpy(d.cards[1], "7B:22:E0:41  11:08");
  d.source = MSRC_BATTERY; d.soc = 78; d.volts = 15.6f; d.ampIn = 3.6f; d.ampMotor = 0.3f; d.ampPi = 1.4f; d.amp5v = 1.9f; d.tteMin = 130;
  for (int i = 0; i < MENU_VOLT_POINTS; ++i) d.voltHist[i] = 15.9f - i * 0.03f;
  d.wifi = true; strcpy(d.ssid, "EvAgi"); strcpy(d.ip, "192.168.1.50"); strcpy(d.host, "sentrybot-2.local"); d.rssi = -58;
  d.piAlive = true; d.piAgeS = 0.4f; d.piCommands = 1284; d.piErrors = 2;
  strcpy(d.version, "2026.12"); strcpy(d.bootReason, "guc geldi"); d.cpuC = 48; d.heapK = 186; d.psramK = 7900;
  d.totalS = 148800; d.totalMeters = 1800; d.stopCount = 7;
  d.deviceCount = 6;
  const char *dev[6] = {"0x20 Guc cikislari", "0x3C Guc ekrani", "0x3F LCD ekran", "0x48 Guc olcumu", "0x68 Denge", "0x76 Hava"};
  for (int i = 0; i < 6; ++i) strcpy(d.devices[i], dev[i]);
  d.alarmCount = 3;
  const MenuAlarm a[3] = {{"14:02", "PIL ZAYIF", 'w'}, {"13:47", "ENGEL 18CM", 'w'}, {"12:10", "PI BAGLANDI", 'i'}};
  for (int i = 0; i < 3; ++i) d.alarms[i] = a[i];
  d.airC = 23.4f; d.airRh = 41; d.airHpa = 1013; d.tofCm = 55; d.heading = 270; d.learnStep = 3;
  strcpy(d.testResult, "LED: TAMAM");
}

static void fillExtreme(MenuData &d) {
  fillTypical(d);
  d.uptimeS = 35999999; d.cm = 400; d.pitch = -89.9f; d.roll = 89.9f; d.pan = 180; d.tilt = 0; d.drive = -2000;
  d.pos[0] = -999999; d.pos[1] = 9999999; d.wantSps[0] = d.realSps[1] = -2000; d.realSps[0] = d.wantSps[1] = 2000;
  for (int i = 0; i < 8; ++i) d.temps[i] = i % 2 ? 125.0f : -55.0f;
  d.soc = 100; d.volts = 29.4f; d.ampIn = -12.3f; d.ampMotor = -10.5f; d.ampPi = 10.2f; d.amp5v = 12.8f; d.tteMin = 99999;
  for (int i = 0; i < MENU_VOLT_POINTS; ++i) d.voltHist[i] = i % 2 ? 29.4f : 0;
  for (bool &ok : d.fuseOk) ok = false;
  strcpy(d.ssid, "Cok Uzun Ag Adi 1234"); strcpy(d.ip, "255.255.255.255"); strcpy(d.host, "sentrybot-2222.local"); d.rssi = -100;
  d.piAgeS = 3599999; d.piCommands = d.piErrors = 4294967295u;
  strcpy(d.version, "2026.12-S3x"); strcpy(d.bootReason, "yazilim hata"); d.cpuC = 125; d.heapK = d.psramK = 99999; d.i2cErrors = 4294967295u;
  d.totalS = 4294967295u; d.totalMeters = 9999999; d.stopCount = 4294967295u;
  d.alarmCount = MENU_ALARMS;
  for (MenuAlarm &a : d.alarms) { strcpy(a.time, "23:59"); strcpy(a.text, "UZUN ALARM ADI"); }
  d.airC = -40; d.airRh = 100; d.airHpa = 1100; d.tofCm = 200; d.heading = 359; d.learnStep = LEARN_KEY_COUNT - 1; d.railPi = true; d.piOffS = 120;
  d.driving = true;
}

static LcdFrame shot(LcdMenu &m, uint32_t now) { LcdFrame f; m.render(f, now); return f; }

static void renderEverything(const char *label, void (*fill)(MenuData &)) {
  for (int style = 0; style < 3; ++style) {
    FakeRobot r;
    fill(r.d);
    g_settings.put(SET_HOME, (float)style);
    LcdMenu m(r, r.d);
    for (int p = 0; p < PG_COUNT; ++p) {
      if (style && p != PG_HOME) continue;
      const int8_t learn = r.d.learnStep;
      m.open((MenuPage)p);
      MenuList l;
      const int steps = Lists::find((MenuPage)p, l) ? l.count : (p == PG_MAIN ? 8 : p == PG_ALARM ? 34 : 9);
      for (int i = 0; i < steps; ++i) {
        const uint32_t now = 1000u + (uint32_t)i * 700u;
        char name[40];
        snprintf(name, sizeof(name), "%s/%d/%d.%d", label, p, style, i);
        inspect(name, shot(m, now), !(p == PG_HOME && style == 1) && p != PG_GRAFIK); // eyes and graph follow the data
        if (p == PG_HOME) { r.d.pan = (float)(i * 22); r.d.estop = i == 5; continue; }
        m.key(p == PG_MAIN ? (MenuKey)(i % 2 ? KEY_DOWN : KEY_RIGHT) : KEY_DOWN, false, now);
        if (p == PG_OGRET) r.d.learnStep = (int8_t)((i * 2) % LEARN_KEY_COUNT);
      }
      r.d.learnStep = learn;
    }
  }
  g_settings = Settings();
}

// Every setting at every reachable value, selected and in edit mode, stays inside the row.
static void renderSettings() {
  for (int p = 0; p < PG_COUNT; ++p) {
    MenuList l;
    if (!Lists::find((MenuPage)p, l) || !l.items) continue;
    for (int i = 0; i < l.count; ++i) {
      if (l.items[i].kind != IT_SET) continue;
      const SettingId id = (SettingId)l.items[i].id;
      const SettingDef &def = SETTING_DEFS[id];
      FakeRobot r;
      LcdMenu m(r, r.d);
      m.open((MenuPage)p);
      for (int k = 0; k < i; ++k) m.key(KEY_DOWN, false, 1);
      for (int s = 0; s < 12; ++s) {
        g_settings.put(id, def.opts ? (float)(s % ((int)def.hi + 1)) : def.lo + roundf((def.hi - def.lo) / def.step * s / 11) * def.step);
        char name[40];
        snprintf(name, sizeof(name), "set/%s.%d", def.key, s);
        inspect(name, shot(m, 1));
        m.key(KEY_OK, false, 1);
        CHECK(m.editing());
        inspect(name, shot(m, 1));
        m.key(KEY_HASH, false, 1);
      }
      g_settings = Settings();
    }
  }
}

static void keys() {
  FakeRobot r;
  fillTypical(r.d);
  r.d.learnStep = -1;
  LcdMenu m(r, r.d);
  uint32_t t = 1000;
  auto press = [&](const char *k, bool rep = false) { m.key(menuKeyFrom(k), rep, t += 100); };

  press("1"); CHECK(m.page() == PG_HAREKET);
  press("#"); CHECK(m.page() == PG_MAIN);
  press("*"); CHECK(m.page() == PG_HOME && m.atHome());
  press("OK"); press("DOWN"); press("OK"); CHECK(m.page() == PG_KAFA);
  press("9"); CHECK(m.page() == PG_SURUS);

  // drive only while held; digits set the speed, leaving the page stops
  r.log.clear();
  press("UP"); press("UP", true); press("UP", true);
  CHECK(r.log.size() == 3 && r.log[0] == std::to_string((int)ACT_DRIVE) + ":1:0");
  press("4"); CHECK(g_settings.getInt(SET_SPEED) == 800);
  press("#"); CHECK(r.did(ACT_STOP) && m.page() == PG_KAFA);

  // 0 stops everything from anywhere, OK re-arms, nothing else gets through
  press("0"); CHECK(r.did(ACT_ESTOP) && r.d.estop);
  inspect("estop", shot(m, t)); inspect("estop", shot(m, t + 600));
  press("1"); CHECK(m.page() == PG_KAFA && r.d.estop);
  r.d.estopButton = true; press("OK"); CHECK(r.d.estop); inspect("estop.button", shot(m, t));
  r.d.estopButton = false; press("OK"); CHECK(!r.d.estop);
  inspect("toast", shot(m, t)); CHECK(text(shot(m, t), 1).find("ROBOT HAZIR") != std::string::npos);
  CHECK(text(shot(m, t + 60000), 0).find("KAFA") != std::string::npos); // the page is back by itself

  // editing: live preview, # restores, OK saves, a forgotten edit times out
  m.open(PG_HAREKET); press("DOWN"); press("DOWN");
  const float old = g_settings.get(SET_SPEED);
  r.saves = 0;
  press("RIGHT"); press("RIGHT"); CHECK(g_settings.get(SET_SPEED) == old + 200 && m.editing());
  press("#"); CHECK(g_settings.get(SET_SPEED) == old && !m.editing() && r.saves == 0 && m.page() == PG_HAREKET);
  press("OK"); press("LEFT"); press("OK"); CHECK(g_settings.get(SET_SPEED) == old - 100 && r.saves == 1);
  press("OK"); press("LEFT"); shot(m, t + LcdMenu::EDIT_TIMEOUT_MS + 1); CHECK(g_settings.get(SET_SPEED) == old - 100 && !m.editing());

  // a held arrow scrolls after a short pause, other keys never repeat
  m.open(PG_IFADE); press("DOWN"); press("DOWN", true); press("DOWN", true); press("DOWN", true);
  CHECK(text(shot(m, t), 0).find("3/20") != std::string::npos);
  r.log.clear(); press("OK"); press("OK", true); CHECK(r.log.size() == 1 && r.did(ACT_CUTE));

  // confirmation only where it matters
  m.open(PG_SES); for (int i = 0; i < 5; ++i) press("DOWN");
  r.log.clear(); press("OK"); CHECK(m.asking() && r.log.empty()); inspect("ask", shot(m, t));
  press("#"); CHECK(!m.asking() && r.d.laser == 0);
  press("OK"); press("OK"); CHECK(r.d.laser == 1);
  press("OK"); CHECK(!m.asking() && r.d.laser == 0); // switching off needs no question

  // refusal text, calibration screen, teaching
  r.refuse = "MOTOR KILITLI"; m.open(PG_MOTOR); press("UP");
  CHECK(text(shot(m, t), 1).find("MOTOR KILITLI") != std::string::npos); r.refuse = nullptr;
  m.open(PG_DENGE); press("OK"); press("OK"); CHECK(r.d.job != nullptr); r.d.jobProgress = 0.43f; inspect("job", shot(m, t));
  press("*"); CHECK(m.page() == PG_DENGE); press("#"); CHECK(r.d.job == nullptr);
  m.open(PG_AYAR); for (int i = 0; i < 4; ++i) press("DOWN");
  press("OK"); press("OK"); CHECK(m.page() == PG_OGRET); r.d.learnStep = -1; shot(m, t); CHECK(m.page() == PG_AYAR);

  // Pi text at home, gone on the next key
  m.goHome();
  const char *lines[4] = {"MERHABA", "", "Ben SentryBOT", "nasilsin"};
  m.showText(lines, t, 5000); inspect("text", shot(m, t)); CHECK(text(shot(m, t), 0).find("MERHABA") != std::string::npos);
  CHECK(text(shot(m, t + 6000), 0).find("MERHABA") == std::string::npos);

  LcdFrame f; Pages::boot(f, 0.62f, "Guc karti: TAMAM", "Kart okuyucu: ..."); inspect("boot", f);
}

static void outsideText() {
  char o[64], rows[LCD_H][LCD_W + 1];
  LcdText::ascii("Çağrı: İyi günler 😀 ş", o, sizeof(o));
  CHECK(std::string(o) == "Cagri: Iyi gunler  s");
  LcdText::ascii("uzun metin", o, 5); CHECK(std::string(o) == "uzun");
  CHECK(LcdText::wrap("Merhaba, ben SentryBOT ve bugun hava cok guzel", rows) == 3);
  CHECK(std::string(rows[0]) == "Merhaba, ben" && std::string(rows[1]) == "SentryBOT ve bugun" && std::string(rows[2]) == "hava cok guzel");
  CHECK(LcdText::wrap("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", rows) == 4);
  CHECK(LcdText::wrap("", rows) == 0 && !rows[0][0]);
}

int main(int argc, char **argv) {
  g_dump = argc > 1 && std::string(argv[1]) == "--dump";
  renderEverything("typical", fillTypical);
  renderEverything("extreme", fillExtreme);
  renderEverything("empty", [](MenuData &) {});
  renderEverything("nobattery", [](MenuData &d) { fillTypical(d); d.source = MSRC_ADAPTER; d.soc = NAN; d.wifi = false; d.ap = true; strcpy(d.ssid, "SentryBOT-S3"); strcpy(d.ip, "192.168.4.1"); d.driveLock = "MOTOR GUCU KAPALI"; d.cm = 18; });
  renderSettings();
  keys();
  outsideText();
  printf("%d renders, %d problems\n", g_renders, g_bad);
  return g_bad ? 1 : 0;
}
