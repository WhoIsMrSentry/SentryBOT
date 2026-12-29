// Power page of the PDB OLED (128x64, CP437 glyphs) and the short fault texts of the alarms.
// Adapter -> "Adaptor 19.5V, xx W / 200 W, %100"; battery -> "type, V, %, A, time left".
#ifndef SENTRY_APP_POWER_DISPLAY_H
#define SENTRY_APP_POWER_DISPLAY_H

#include <Arduino.h>
#include <math.h>
#include <stdio.h>
#include "../xConfig.h"
#include "xPowerTypes.h"
#include "../peripherals/xPdbOled.h"

namespace PowerText {

static inline float nz(float v) { return isnan(v) ? 0.0f : v; }

static inline void battLabel(char *out, size_t n) {
  switch (battChemistry()) {
    case PDB_CHEM_LIFEPO4:  snprintf(out, n, "LiFePO4 %dS", (int)battCells()); break;
    case PDB_CHEM_LEADACID: snprintf(out, n, "Aku %dV", (int)battCells() * 2); break;
    default:                snprintf(out, n, "Li-ion %dS", (int)battCells()); break;
  }
}

// "2s15dk" (saat/dakika), "45dk" or "--"
static inline void duration(float minutes, char *out, size_t n) {
  if (isnan(minutes) || minutes < 0.0f) { snprintf(out, n, "--"); return; }
  long m = min(5999L, (long)lroundf(minutes)); // cap at 99s59dk
  if (m >= 60) snprintf(out, n, "%lds%02lddk", m / 60, m % 60);
  else snprintf(out, n, "%lddk", m);
}

static inline void currents(const PowerSnapshot &s, char *out, size_t n) {
  snprintf(out, n, "Pi%.2f 5V%.2f M%.2f", nz(s.i_pi), nz(s.i_5v), nz(s.i_motor));
}

// Plain-ASCII fault messages (LCD has no Turkish glyphs) and 10-char OLED headlines.
static inline const char *faultText(uint8_t f) {
  switch (f) {
    case PWR_FAULT_HEAD_FUSE:   return "KAFA SIGORTASI ATTI";
    case PWR_FAULT_PI_FUSE:     return "PI SIGORTASI ATTI";
    case PWR_FAULT_MOTOR_FUSE:  return "MOTOR SIGORTASI ATTI";
    case PWR_FAULT_MOTOR_STUCK: return "MOTOR ANAHTARI ARIZA";
    case PWR_FAULT_ADS:         return "GUC OLCUMU YOK";
    case PWR_FAULT_PROFILE:     return "PIL PROFILI YOK";
    default:                    return "GUC ARIZASI";
  }
}

static inline const char *faultShort(uint8_t f) {
  switch (f) {
    case PWR_FAULT_HEAD_FUSE:   return "SIG KAFA!";
    case PWR_FAULT_PI_FUSE:     return "SIG PI!";
    case PWR_FAULT_MOTOR_FUSE:  return "SIG MOTOR!";
    case PWR_FAULT_MOTOR_STUCK: return "MOT ANAH!";
    case PWR_FAULT_ADS:         return "OLCUM YOK!";
    case PWR_FAULT_PROFILE:     return "PROFIL YOK";
    default:                    return "ARIZA!";
  }
}

static inline int firstFault(const PowerSnapshot &s) {
  for (uint8_t f = 0; f < PWR_FAULT_COUNT; ++f) {
    if (powerFaultActive(s, f)) return f;
  }
  return -1;
}

static inline bool convHot(const PowerSnapshot &s) { return !isnan(s.conv_c) && s.conv_c >= PDB_CONV_WARN_C; }

// Hardware fault first, then converter overheat, then policy warning, else rail/fan summary.
static inline void status(const PowerSnapshot &s, char *out, size_t n) {
  int f = firstFault(s);
  if (f >= 0) { snprintf(out, n, "! %s", faultText((uint8_t)f)); return; }
  if (convHot(s)) { snprintf(out, n, "! DONUSTURUCU %dC", (int)lroundf(s.conv_c)); return; }
  switch (s.policy) {
    case PWR_POL_WARN:      snprintf(out, n, "! PIL ZAYIF %d%%", (int)nz(s.soc)); return;
    case PWR_POL_MOTOR_CUT: snprintf(out, n, "! MOTOR KESILDI"); return;
    case PWR_POL_SHUTDOWN:  snprintf(out, n, "! PI KAPANIYOR %lus", (unsigned long)(s.pi_off_in_ms / 1000UL)); return;
    case PWR_POL_PI_OFF:    snprintf(out, n, "! PI KAPALI"); return;
    default: break;
  }
  snprintf(out, n, "MOT:%s PI:%s FAN%u%%", s.rail_motor ? "ON" : "OFF", s.rail_pi ? "ON" : "OFF", (unsigned)s.fan_duty);
}

static inline const char *doubt(const PowerSnapshot &s) { return s.basis == PWR_BASIS_PRIOR ? "?" : ""; }

static inline float loadPct(const PowerSnapshot &s) { return nz(s.p_in) * 100.0f / (float)PDB_ADAPTER_W; }

} // namespace PowerText

static inline void renderPowerOled(PdbOled &o, const PowerSnapshot &s) {
  using namespace PowerText;
  char title[24], big[16], l1[24], l2[24], l3[24], tl[12];
  o.beginFrame();
  if (!s.valid || s.src == PWR_SRC_UNKNOWN) {
    o.text(0, 0, 1, "G\x81\x87 KARTI");
    if (!s.ads_ok) o.text(0, 16, 2, "ADS1115?");
    else if (!s.valid) o.text(0, 16, 2, "GIRIS YOK");
    else { snprintf(big, sizeof(big), "%.2fV", nz(s.v_in)); o.text(0, 16, 2, big); o.text(0, 40, 1, "Kaynak belirleniyor"); }
    o.endFrame();
    return;
  }
  currents(s, l2, sizeof(l2));
  status(s, l3, sizeof(l3));
  if (s.src == PWR_SRC_BATTERY) {
    battLabel(l1, sizeof(l1));
    snprintf(title, sizeof(title), "%.11s %.2fV%s", l1, nz(s.v_in), doubt(s));
    snprintf(big, sizeof(big), "%%%d %.2fA", (int)lroundf(nz(s.soc)), nz(s.i_in));
    duration(s.tte_min, tl, sizeof(tl));
    snprintf(l1, sizeof(l1), "%.0fW  Kalan %.8s", nz(s.p_in), tl);
    o.bar(29, 7, nz(s.soc));
  } else if (s.src == PWR_SRC_ADAPTER) {
    snprintf(title, sizeof(title), "Adapt\x94r %.1fV%s", nz(s.v_in), doubt(s));
    snprintf(big, sizeof(big), "%%100 %.0fW", nz(s.p_in));
    snprintf(l1, sizeof(l1), "%.0fW / %dW  %.2fA", nz(s.p_in), (int)PDB_ADAPTER_W, nz(s.i_in));
    o.bar(29, 7, loadPct(s));
  } else {
    snprintf(title, sizeof(title), "DC kaynak %.2fV", nz(s.v_in));
    snprintf(big, sizeof(big), "%.0fW %.2fA", nz(s.p_in), nz(s.i_in));
    snprintf(l1, sizeof(l1), "%s", battCells() > 0 ? "Pil profili uymuyor" : "Pil profili yok");
  }
  int fault = firstFault(s);
  if (fault >= 0) snprintf(big, sizeof(big), "%s", faultShort((uint8_t)fault)); // headline the fault
  o.text(0, 0, 1, title);
  o.text(0, 11, 2, big);
  o.text(0, 38, 1, l1);
  o.text(0, 47, 1, l2);
  o.text(0, 56, 1, l3);
  o.endFrame();
}

#endif // SENTRY_APP_POWER_DISPLAY_H
