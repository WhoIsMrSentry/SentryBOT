// The LCD menu itself: navigation, editing, confirmations, messages. The IR remote, the web
// remote and the Pi ("ir_key") all end up in key().
#ifndef SENTRY_APP_MENU_H
#define SENTRY_APP_MENU_H

#include "xMenuLists.h"
#include "xMenuPages.h"

class LcdMenu {
public:
  LcdMenu(MenuHost &host, const MenuData &data) : _host(host), _d(data) {}

  static constexpr uint32_t EDIT_TIMEOUT_MS = 20000; // a forgotten edit falls back to the old value
  static constexpr uint8_t HOLD_START = 3;           // repeats before a held arrow starts to scroll
  static constexpr uint8_t HOLD_FAST = 12;           // ... and before numbers move 5 steps at a time

  // repeat = the key is still held (IR repeat code / finger still on the web remote).
  void key(MenuKey k, bool repeat, uint32_t now) {
    if (k == KEY_NONE) return;
    _keyMs = now;
    _held = repeat ? (uint8_t)(_held < 255 ? _held + 1 : 255) : 0;
    if (repeat && !repeats(k)) return;
    if (_d.estop && _page != PG_ALARM) { if (k == KEY_OK) rearm(now); return; }
    if (k == KEY_0) { closeAll(); _host.act(ACT_ESTOP, 0, 0); return; }
    if (_d.job) { if (k == KEY_HASH) _host.act(ACT_CAL_CANCEL, 0, 0); return; }
    if (_asking) { answer(k, now); return; }
    if (dismissMessage(now) && (k == KEY_HASH || k == KEY_STAR)) return;
    if (_editing) { editKey(k, now); return; }
    if (k == KEY_STAR) { goHome(); return; }
    if (k == KEY_HASH) { back(); return; }
    if (k == KEY_9 && _page != PG_SURUS) { enter(favourite()); return; }
    MenuList l;
    if (Lists::find(_page, l)) listKey(l, k, now);
    else pageKey(k, now);
  }

  void render(LcdFrame &f, uint32_t now) {
    expire(now);
    if (_d.estop) _asking = false;
    const PageView v{_d, _sel[_page], now};
    if (_d.estop && _page != PG_ALARM) Pages::emergency(v, f);
    else if (_d.job) Pages::job(v, f);
    else if (_asking) Pages::question(_ask.ask1, _ask.ask2, f);
    else if (_toastUntil) { f.clear(); Draw::mid(f, 1, _toast[0]); Draw::mid(f, 2, _toast[1]); }
    else if (_textUntil) f = _text;
    else { f.clear(); if (!Pages::render(_page, v, f)) renderList(f); }
  }

  // Short message over the page; the page comes back by itself.
  void toast(const char *a, const char *b, uint32_t now) {
    snprintf(_toast[0], sizeof(_toast[0]), "%s", a);
    snprintf(_toast[1], sizeof(_toast[1]), "%s", b ? b : "");
    _toastUntil = later(now, (uint32_t)g_settings.getInt(SET_TOAST_S) * 1000);
  }

  // Text from the Pi (speech, notes) instead of the page until it expires or a key is pressed.
  void showText(const char *const lines[LCD_H], uint32_t now, uint32_t ms) {
    for (uint8_t r = 0; r < LCD_H; ++r) Draw::mid(_text, r, lines[r]);
    _textUntil = later(now, ms);
  }
  void clearText() { _textUntil = 0; }

  void goHome() { leave(); _depth = 0; _page = PG_HOME; }
  void open(MenuPage p) { goHome(); if (p != PG_HOME) enter(p); }
  MenuPage page() const { return _page; }
  bool atHome() const { return _page == PG_HOME && !_asking && !_editing; }
  bool editing() const { return _editing; }
  bool asking() const { return _asking; }

private:
  static uint32_t later(uint32_t now, uint32_t ms) { uint32_t t = now + ms; return t ? t : 1; }

  bool repeats(MenuKey k) const {
    if (k < KEY_UP || k > KEY_RIGHT) return false;
    return _page == PG_SURUS || _held >= HOLD_START;
  }

  static MenuPage favourite() {
    static const MenuPage P[4] = {PG_SURUS, PG_MESAFE, PG_AKIM, PG_ALARM};
    return P[g_settings.getInt(SET_FAV) & 3];
  }

  // ---------- navigation ----------
  void enter(MenuPage p) {
    leave();
    if (p == _page) return;
    if (_depth < sizeof(_stack)) _stack[_depth++] = _page;
    _page = p;
    MenuList l;
    if (!Lists::find(p, l) && p != PG_MAIN) _sel[p] = 0; // lists remember their position
  }
  void back() {
    leave();
    _page = _depth ? (MenuPage)_stack[--_depth] : PG_HOME;
  }
  void leave() {
    cancelEdit();
    if (_page == PG_SURUS) _host.act(ACT_STOP, 0, 0);
    if (_page == PG_OGRET && _d.learnStep >= 0) _host.act(ACT_LEARN_CANCEL, 0, 0);
  }
  void closeAll() { cancelEdit(); _asking = false; _toastUntil = 0; _textUntil = 0; }

  bool dismissMessage(uint32_t) {
    bool any = _toastUntil || _textUntil;
    _toastUntil = 0;
    _textUntil = 0;
    return any;
  }

  void expire(uint32_t now) {
    if (_toastUntil && (int32_t)(now - _toastUntil) >= 0) _toastUntil = 0;
    if (_textUntil && (int32_t)(now - _textUntil) >= 0) _textUntil = 0;
    if (_editing && (uint32_t)(now - _keyMs) >= EDIT_TIMEOUT_MS) cancelEdit();
    if (_page == PG_OGRET && _d.learnStep < 0) back(); // finished or timed out
  }

  void rearm(uint32_t now) {
    const char *why = _host.act(ACT_REARM, 0, 0);
    if (why) return; // the overlay already says why (button still pressed)
    toast("ROBOT HAZIR", "Motor ve servo acik", now);
  }

  // ---------- actions ----------
  bool run(MenuAct a, int x, int y, uint32_t now) {
    const char *why = _host.act(a, x, y);
    if (why) toast(why, "", now);
    return !why;
  }

  void runItem(const MenuItem &it, uint32_t now) {
    if (!run((MenuAct)it.id, it.a, it.b, now)) return;
    if (it.done1) toast(it.done1, it.done2, now);
    if (it.id == ACT_LEARN_START) enter(PG_OGRET);
    if (it.id == ACT_FACTORY) goHome();
  }

  void answer(MenuKey k, uint32_t now) {
    if (k != KEY_OK && k != KEY_HASH) return;
    _asking = false;
    if (k == KEY_OK) runItem(_ask, now);
  }

  void ask(const MenuItem &it) { _ask = it; _asking = true; }
  void ask(MenuAct a, const char *q1, const char *q2) { ask(Lists::ask("", a, q1, q2)); }

  // ---------- editing a setting ----------
  void startEdit(SettingId id, int dir) {
    _editing = true;
    _editId = id;
    _editOld = g_settings.get(id);
    if (dir) bump(dir);
  }
  void bump(int dir) {
    float v = g_settings.get(_editId);
    const bool fast = _held >= HOLD_FAST && !SETTING_DEFS[_editId].opts;
    for (uint8_t i = 0; i < (fast ? 5 : 1); ++i) v = Settings::bumped(_editId, v, dir);
    _host.setting(_editId, v, false);
  }
  void cancelEdit() {
    if (!_editing) return;
    _editing = false;
    _host.setting(_editId, _editOld, false);
  }
  void editKey(MenuKey k, uint32_t now) {
    if (k == KEY_LEFT || k == KEY_RIGHT) bump(k == KEY_RIGHT ? 1 : -1);
    else if (k == KEY_HASH) cancelEdit();
    else if (k == KEY_OK) {
      _editing = false;
      _host.setting(_editId, g_settings.get(_editId), true);
      toast("KAYDEDILDI", "", now);
    }
  }

  // ---------- list pages ----------
  void listKey(const MenuList &l, MenuKey k, uint32_t now) {
    uint8_t &s = _sel[_page];
    if (k == KEY_UP) s = (uint8_t)((s + l.count - 1) % l.count);
    if (k == KEY_DOWN) s = (uint8_t)((s + 1) % l.count);
    if (k != KEY_OK && k != KEY_LEFT && k != KEY_RIGHT) return;
    const MenuItem it = Lists::item(_page, l, s);
    if (it.kind == IT_SET) startEdit((SettingId)it.id, k == KEY_OK ? 0 : (k == KEY_RIGHT ? 1 : -1));
    else if (k == KEY_LEFT) return;
    else if (it.kind == IT_PAGE) enter((MenuPage)it.id);
    else if (k != KEY_OK) return;
    else if (it.ask1 && (!it.askIf || it.askIf(_d))) ask(it);
    else runItem(it, now);
  }

  void itemText(const MenuItem &it, bool on, char *out, size_t n) const {
    char v[20] = "";
    const char *label = it.label;
    if (it.kind == IT_SET) {
      label = SETTING_DEFS[it.id].lcd;
      Settings::format((SettingId)it.id, g_settings.get((SettingId)it.id), v, sizeof(v));
      for (char *p = v; *p; ++p) if (*p == '`') *p = G_DEG[0];
    } else if (it.value) it.value(_d, v, sizeof(v));
    if (!v[0]) snprintf(out, n, "%s", label);
    else if (on && _editing) snprintf(out, n, strlen(label) + strlen(v) + 3 > LCD_W - 2 ? "%s<%s>" : "%s <%s>", label, v);
    else snprintf(out, n, "%s: %s", label, v);
  }

  void renderList(LcdFrame &f) {
    MenuList l;
    if (!Lists::find(_page, l)) return;
    const uint8_t s = _sel[_page];
    uint8_t &top = _top[_page];
    if (s < top) top = s;
    if (s > top + 2) top = s - 2;
    char x[8];
    snprintf(x, sizeof(x), "%u/%u", s + 1u, l.count);
    Draw::title(f, l.title, x);
    for (uint8_t r = 0; r < 3 && top + r < l.count; ++r) {
      Draw::Buf b;
      itemText(Lists::item(_page, l, top + r), top + r == s, b, sizeof(b));
      Draw::selectable(f, 1 + r, top + r == s, b);
    }
  }

  // ---------- free-form pages ----------
  void scroll(MenuKey k, int count) { // three rows visible
    uint8_t &s = _sel[_page];
    if (k == KEY_UP && s > 0) --s;
    if (k == KEY_DOWN && s + 3 < count) ++s;
  }
  void cycle(MenuKey k, int count) {
    uint8_t &s = _sel[_page];
    if (count <= 0) { s = 0; return; }
    if (k == KEY_UP) s = (uint8_t)((s + count - 1) % count);
    if (k == KEY_DOWN) s = (uint8_t)((s + 1) % count);
  }

  void pageKey(MenuKey k, uint32_t now) {
    const int dx = k == KEY_RIGHT ? 1 : (k == KEY_LEFT ? -1 : 0), dy = k == KEY_UP ? 1 : (k == KEY_DOWN ? -1 : 0);
    uint8_t &s = _sel[_page];
    switch (_page) {
      case PG_HOME: homeKey(k, dx); break;
      case PG_MAIN: mainKey(k, dx); break;
      case PG_SURUS: driveKey(k, dx, dy, now); break;
      case PG_MOTOR:
        if (dy) run(ACT_STEP, 0, dy * 50, now);
        if (dx) run(ACT_STEP, 1, dx * 50, now);
        break;
      case PG_KAFA_EL:
        if (dy) s ^= 1;
        if (k == KEY_OK) run(ACT_HEAD_PRESET, 0, 0, now);
        if (dx) {
          const int d = dx * (_held ? 4 : 2);
          run(ACT_HEAD, (int)lroundf(_d.pan) + (s ? 0 : d), (int)lroundf(_d.tilt) + (s ? d : 0), now);
        }
        break;
      case PG_MESAFE:
        if (k != KEY_OK) break;
        _host.setting(SET_AVOID, g_settings.on(SET_AVOID) ? 0 : 1, true);
        toast(g_settings.on(SET_AVOID) ? "KACINMA ACIK" : "KACINMA KAPALI", "", now);
        break;
      case PG_DENGE: if (k == KEY_OK && _d.imuOk) ask(ACT_CAL_IMU, "SU AN DUZ MU?", "Yeni sifir noktasi"); break;
      case PG_ISI: scroll(k, Pages::probeCount(_d)); break;
      case PG_ADLAR: zoneKey(k, dx, now); break;
      case PG_ALARM:
        scroll(k, _d.alarmCount + 2);
        if (k == KEY_OK && _d.alarmCount) { s = 0; ask(ACT_CLEAR_ALARMS, "ALARMLAR SILINSIN", ""); }
        break;
      case PG_SISTEM: scroll(k, Pages::SYSTEM_ROWS); break;
      case PG_I2C: scroll(k, _d.deviceCount); break;
      case PG_TEST:
        cycle(k, TEST_COUNT);
        if (k == KEY_OK) { _host.act(ACT_TEST, s, 0); s = (uint8_t)((s + 1) % TEST_COUNT); }
        break;
      default: break;
    }
  }

  void homeKey(MenuKey k, int dx) {
    if (dx) _host.setting(SET_HOME, Settings::bumped(SET_HOME, g_settings.get(SET_HOME), dx), true);
    if (k == KEY_OK) enter(PG_MAIN);
    if (k >= KEY_1 && k <= KEY_8) { enter(PG_MAIN); mainKey(k, 0); }
  }

  void mainKey(MenuKey k, int dx) {
    uint8_t &s = _sel[PG_MAIN];
    if (k == KEY_UP) s = (s + 6) % 8;
    if (k == KEY_DOWN) s = (s + 2) % 8;
    if (dx) s ^= 1;
    if (k >= KEY_1 && k <= KEY_8) s = (uint8_t)(k - KEY_1);
    if (k == KEY_OK || (k >= KEY_1 && k <= KEY_8)) enter(Pages::MAIN[s].page);
  }

  // Wheels turn only while the key is held: every repeat renews the dead-man.
  void driveKey(MenuKey k, int dx, int dy, uint32_t now) {
    if (k >= KEY_1 && k <= KEY_9) { _host.setting(SET_SPEED, (k - KEY_0) * 200.0f, true); return; }
    if (k == KEY_OK) { _host.act(ACT_STOP, 0, 0); return; }
    if (!dx && !dy) return;
    const char *why = _host.act(ACT_DRIVE, dy, dx);
    if (why && !_held && !_d.driveLock) toast(why, "", now);
  }

  void zoneKey(MenuKey k, int dx, uint32_t now) {
    const uint8_t n = Pages::probeCount(_d);
    cycle(k, n);
    if (!dx || !n) return;
    const int i = Pages::probeAt(_d, _sel[_page]);
    run(ACT_ZONE_NAME, i, (_d.zone[i] + dx + ZONE_NAME_COUNT) % ZONE_NAME_COUNT, now);
  }

  MenuHost &_host;
  const MenuData &_d;
  MenuPage _page{PG_HOME};
  uint8_t _stack[8]{};
  uint8_t _depth{0};
  uint8_t _sel[PG_COUNT]{};
  uint8_t _top[PG_COUNT]{};
  uint8_t _held{0};
  uint32_t _keyMs{0};
  bool _editing{false};
  SettingId _editId{SET_HOME};
  float _editOld{0};
  bool _asking{false};
  MenuItem _ask{};
  char _toast[2][LCD_W + 1]{};
  uint32_t _toastUntil{0};
  LcdFrame _text;
  uint32_t _textUntil{0};
};

#endif // SENTRY_APP_MENU_H
