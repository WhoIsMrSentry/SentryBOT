// The list pages of the LCD menu: one row of data per entry.
#ifndef SENTRY_APP_MENU_LISTS_H
#define SENTRY_APP_MENU_LISTS_H

#include "xMenuTypes.h"

enum ItemKind : uint8_t { IT_PAGE, IT_SET, IT_ACT };

struct MenuItem {
  const char *label;
  ItemKind kind;
  uint8_t id;       // MenuPage, SettingId or MenuAct
  int16_t a, b;
  void (*value)(const MenuData &d, char *out, size_t n); // text after "label: "
  const char *done1, *done2;                             // toast after success
  const char *ask1, *ask2;                               // confirmation, asked when askIf says so
  bool (*askIf)(const MenuData &d);
};

struct MenuList { const char *title; const MenuItem *items; uint8_t count; };

namespace Lists {

typedef void (*ValueFn)(const MenuData &d, char *out, size_t n);
typedef bool (*CondFn)(const MenuData &d);

static constexpr MenuItem page(const char *l, MenuPage p) { return {l, IT_PAGE, p, 0, 0, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr}; }
static constexpr MenuItem set(SettingId s) { return {nullptr, IT_SET, s, 0, 0, nullptr, nullptr, nullptr, nullptr, nullptr, nullptr}; }
static constexpr MenuItem act(const char *l, MenuAct a, int16_t x = 0, const char *d1 = nullptr, const char *d2 = nullptr) {
  return {l, IT_ACT, a, x, 0, nullptr, d1, d2, nullptr, nullptr, nullptr};
}
static constexpr MenuItem state(const char *l, MenuAct a, int16_t x, ValueFn v, const char *q1 = nullptr, const char *q2 = nullptr, CondFn c = nullptr) {
  return {l, IT_ACT, a, x, 0, v, nullptr, nullptr, q1, q2, c};
}
static constexpr MenuItem ask(const char *l, MenuAct a, const char *q1, const char *q2, const char *d1 = nullptr, const char *d2 = nullptr) {
  return {l, IT_ACT, a, 0, 0, nullptr, d1, d2, q1, q2, nullptr};
}

static inline void onOff(char *out, size_t n, bool on) { snprintf(out, n, "%s", on ? "ACIK" : "KAPALI"); }
static inline void vSit(const MenuData &d, char *o, size_t n) { snprintf(o, n, "%s", d.sit ? "OTUR" : "AYAKTA"); }
static inline void vMotor(const MenuData &d, char *o, size_t n) { onOff(o, n, d.railMotor); }
static inline void vPi(const MenuData &d, char *o, size_t n) {
  if (d.piOffS > 0) snprintf(o, n, "%ds", d.piOffS);
  else onOff(o, n, d.railPi);
}
static inline void vLaser1(const MenuData &d, char *o, size_t n) { onOff(o, n, d.laser & 1); }
static inline void vLaser2(const MenuData &d, char *o, size_t n) { onOff(o, n, d.laser & 2); }
static inline bool motorIsOn(const MenuData &d) { return d.railMotor; }
static inline bool piIsOn(const MenuData &d) { return d.railPi && d.piOffS <= 0; }
static inline bool laser1Off(const MenuData &d) { return !(d.laser & 1); }
static inline bool laser2Off(const MenuData &d) { return !(d.laser & 2); }

static const MenuItem HAREKET[] = {
  page("Kumandayla sur", PG_SURUS), state("Kalk/otur", ACT_SIT, 0, vSit), set(SET_SPEED), set(SET_ACCEL),
  set(SET_AVOID), set(SET_AVOID_CM), page("Motor testi", PG_MOTOR), page("Enkoder ve PID", PG_PID),
  act("Konumu sifirla", ACT_ZERO_POS, 0, "KONUM SIFIRLANDI")};
static const MenuItem PID[] = {
  page("Canli hiz", PG_ENK), set(SET_KP), set(SET_KI), set(SET_KD),
  act("Sikisma sil", ACT_CLEAR_STALL, 0, "SIKISMA SILINDI"),
  ask("Enkoder kalibre", ACT_CAL_ENCODER, "ENKODER KALIBRE", "Tekeri elle cevir")};
static const MenuItem KAFA[] = {
  page("Elle cevir", PG_KAFA_EL), page("Hazir konumlar", PG_KONUM), set(SET_LIVE), set(SET_SERVO),
  page("Sinirlar", PG_SINIR), act("Ortala", ACT_HEAD_PRESET, 0, "KAFA ORTALANDI")};
static const MenuItem KONUM[] = {
  act("Orta", ACT_HEAD_PRESET, 0, "KAFA: ORTA"), act("Sola bak", ACT_HEAD_PRESET, 1, "KAFA: SOLA BAK"),
  act("Saga bak", ACT_HEAD_PRESET, 2, "KAFA: SAGA BAK"), act("Yukari", ACT_HEAD_PRESET, 3, "KAFA: YUKARI"),
  act("Asagi", ACT_HEAD_PRESET, 4, "KAFA: ASAGI"), act("Kayit 1", ACT_HEAD_PRESET, 5, "KAFA: KAYIT 1"),
  act("Kayit 2", ACT_HEAD_PRESET, 6, "KAFA: KAYIT 2"), act("1 olarak kaydet", ACT_HEAD_SAVE, 5, "KAYIT 1 GUNCELLENDI"),
  act("2 olarak kaydet", ACT_HEAD_SAVE, 6, "KAYIT 2 GUNCELLENDI")};
static const MenuItem SINIR[] = {set(SET_PAN_LO), set(SET_PAN_HI), set(SET_TILT_LO), set(SET_TILT_HI)};
static const MenuItem SENSOR[] = {
  page("Mesafe", PG_MESAFE), page("Denge", PG_DENGE), page("Sicaklik", PG_ISI), page("Kart okuyucu", PG_RFID),
  page("Enkoder", PG_ENK), page("Ek sensorler", PG_EK)};
static const MenuItem GUC[] = {
  page("Pil", PG_PIL), page("Akimlar", PG_AKIM), page("Voltaj grafigi", PG_GRAFIK), page("Motor ve Pi gucu", PG_HAT),
  page("Sigortalar", PG_SIGORTA), set(SET_FAN_MODE), set(SET_FAN), page("Pil profili", PG_PROFIL),
  ask("Akim sifirla", ACT_CAL_CURRENT, "AKIM SIFIRLANSIN", "Motorlar durmali", "AKIM SIFIRLANDI")};
static const MenuItem HAT[] = {
  state("Motor gucu", ACT_RAIL_MOTOR, 0, vMotor, "MOTOR GUCU KESILSIN", "Robot hareket edemez", motorIsOn),
  state("Pi gucu", ACT_RAIL_PI, 0, vPi, "PI KAPATILSIN", "Once duzgun kapanir", piIsOn)};
static const MenuItem PROFIL[] = {set(SET_CHEM), set(SET_CELLS), set(SET_MAH)};
static const MenuItem SES[] = {
  page("Melodiler", PG_MELODI), page("Ifadeler", PG_IFADE), set(SET_SOUND_OUT), set(SET_FREQ), set(SET_BEEP),
  state("Lazer 1", ACT_LASER, 1, vLaser1, "LAZER ACILSIN MI?", "Goze tutma!", laser1Off),
  state("Lazer 2", ACT_LASER, 2, vLaser2, "LAZER ACILSIN MI?", "Goze tutma!", laser2Off),
  set(SET_LASER_OFF), set(SET_LED), act("LED testi", ACT_LED_TEST, 0, "LED TESTI", "3 saniye")};
static const MenuItem AG[] = {
  page("Baglanti", PG_WIFI), page("Raspberry Pi", PG_PI), page("Web adresi", PG_ADRES), set(SET_NTP),
  ask("Kurulum agi ac", ACT_SETUP_AP, "KURULUM AGI ACILSIN", "Wi-Fi kesilir", "AG ACILDI")};
static const MenuItem AYAR[] = {
  set(SET_HOME), set(SET_BACKLIGHT), set(SET_TOAST_S), set(SET_FAV),
  ask("Kumanda ogret", ACT_LEARN_START, "KUMANDA OGRET", "17 tusa basilacak"), page("Sensor adlari", PG_ADLAR),
  page("Pil profili", PG_PROFIL),
  ask("Fabrika ayari", ACT_FACTORY, "AYARLAR SILINSIN", "Kalibrasyon kalir", "FABRIKA AYARI")};
static const MenuItem TANI[] = {
  page("Alarmlar", PG_ALARM), page("Sistem", PG_SISTEM), page("I2C cihazlari", PG_I2C), page("Donanim testi", PG_TEST),
  page("Kalibrasyon", PG_KAL), page("Istatistik", PG_STAT),
  ask("Yeniden baslat", ACT_REBOOT, "YENIDEN BASLASIN", "Motorlar durur", "BASLIYOR")};
static const MenuItem KAL[] = {
  ask("Denge", ACT_CAL_IMU, "SU AN DUZ MU?", "Yeni sifir noktasi"),
  ask("Enkoder", ACT_CAL_ENCODER, "ENKODER KALIBRE", "Tekeri elle cevir"),
  ask("Akim sensorleri", ACT_CAL_CURRENT, "AKIM SIFIRLANSIN", "Motorlar durmali", "AKIM SIFIRLANDI"),
  act("Kafa merkezi", ACT_HEAD_SAVE, 0, "MERKEZ KAYDEDILDI")};

// Null when the page is not a list. Songs and expressions are generated from their name tables.
static inline bool find(MenuPage p, MenuList &out) {
#define LIST(pg, title, arr) case pg: out = {title, arr, (uint8_t)(sizeof(arr) / sizeof(arr[0]))}; return true;
  switch (p) {
    LIST(PG_HAREKET, "HAREKET", HAREKET)
    LIST(PG_PID, "ENKODER VE PID", PID)
    LIST(PG_KAFA, "KAFA", KAFA)
    LIST(PG_KONUM, "HAZIR KONUM", KONUM)
    LIST(PG_SINIR, "KAFA SINIRI", SINIR)
    LIST(PG_SENSOR, "SENSOR", SENSOR)
    LIST(PG_GUC, "GUC", GUC)
    LIST(PG_HAT, "GUC HATLARI", HAT)
    LIST(PG_PROFIL, "PIL PROFILI", PROFIL)
    LIST(PG_SES, "SES VE ISIK", SES)
    LIST(PG_AG, "AG", AG)
    LIST(PG_AYAR, "AYARLAR", AYAR)
    LIST(PG_TANI, "TANILAMA", TANI)
    LIST(PG_KAL, "KALIBRASYON", KAL)
    case PG_MELODI: out = {"MELODILER", nullptr, (uint8_t)(sizeof(SONG_NAMES) / sizeof(SONG_NAMES[0]))}; return true;
    case PG_IFADE: out = {"IFADELER", nullptr, (uint8_t)(sizeof(CUTE_NAMES) / sizeof(CUTE_NAMES[0]))}; return true;
    default: return false;
  }
#undef LIST
}

static inline MenuItem item(MenuPage p, const MenuList &l, uint8_t i) {
  if (l.items) return l.items[i];
  return p == PG_MELODI ? act(SONG_NAMES[i], ACT_SONG, i, SONG_NAMES[i]) : act(CUTE_NAMES[i], ACT_CUTE, i, CUTE_NAMES[i]);
}

} // namespace Lists

#endif // SENTRY_APP_MENU_LISTS_H
