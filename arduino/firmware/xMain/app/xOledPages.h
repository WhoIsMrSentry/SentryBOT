// Graphic pages for the power board's OLED. They follow the page shown on the LCD: balance horizon,
// distance graph, QR code of the web address. Every other page (and any power fault) shows power.
#ifndef SENTRY_APP_OLED_PAGES_H
#define SENTRY_APP_OLED_PAGES_H

#include <Arduino.h>
#include <qrcode.h>
#include "../peripherals/xPdbOled.h"
#include "xMenuBridge.h"

namespace OledPages {

static inline void horizon(PdbOled &o, const MenuData &d) {
  static constexpr int R = 31;
  Adafruit_SSD1306 &g = o.gfx();
  char s[12];
  o.text(74, 6, 1, "DENGE");
  if (!d.imuOk) { o.text(74, 28, 1, "YOK"); return; }
  const float slope = tanf(constrain(d.roll, -80.0f, 80.0f) * DEG_TO_RAD);
  for (int x = -R; x <= R; ++x) { // ground below the horizon line
    const int h = (int)sqrtf((float)(R * R - x * x));
    const int y = constrain((int)lroundf(d.pitch - x * slope), -h, h);
    g.drawFastVLine(32 + x, 32 + y, h - y + 1, SSD1306_WHITE);
  }
  g.drawCircle(32, 32, R, SSD1306_WHITE);
  g.fillRect(16, 31, 12, 3, SSD1306_INVERSE);
  g.fillRect(37, 31, 12, 3, SSD1306_INVERSE);
  snprintf(s, sizeof(s), "O/A %+.0f\xF8", d.pitch);
  o.text(74, 26, 1, s);
  snprintf(s, sizeof(s), "Yan %+.0f\xF8", d.roll);
  o.text(74, 42, 1, s);
}

static inline void distance(PdbOled &o, const MenuData &d) {
  static constexpr int TOP = 20, H = 44;
  static constexpr float FULL_CM = 200.0f;
  static uint8_t hist[PdbOled::W] = {}; // bar heights, newest last
  Adafruit_SSD1306 &g = o.gfx();
  const auto height = [](float cm) { return (uint8_t)constrain((int)lroundf(cm / FULL_CM * H), 0, H); };
  memmove(hist, hist + 1, sizeof(hist) - 1);
  hist[PdbOled::W - 1] = isnan(d.cm) ? 0 : height(d.cm);
  char s[12] = "-- cm";
  if (!isnan(d.cm)) snprintf(s, sizeof(s), "%d cm", (int)lroundf(d.cm));
  o.text(0, 0, 2, s);
  for (int x = 0; x < PdbOled::W; ++x) g.drawFastVLine(x, TOP + H - hist[x], hist[x], SSD1306_WHITE);
  const int limit = TOP + H - height(g_settings.get(SET_AVOID_CM));
  for (int x = 0; x < PdbOled::W; x += 6) g.drawFastHLine(x, limit, 3, SSD1306_INVERSE);
}

// The code is made once per address and kept as bits.
static constexpr int QR_MAX = 29; // version 3
static uint32_t g_qr[QR_MAX];
static int g_qrSize = 0;
static inline void keepQr(esp_qrcode_handle_t q) {
  g_qrSize = min(esp_qrcode_get_size(q), QR_MAX);
  for (int y = 0; y < g_qrSize; ++y) {
    g_qr[y] = 0;
    for (int x = 0; x < g_qrSize; ++x) if (esp_qrcode_get_module(q, x, y)) g_qr[y] |= 1UL << x;
  }
}

static inline void webCode(PdbOled &o, const MenuData &d) {
  static char made[16] = "";
  Adafruit_SSD1306 &g = o.gfx();
  if (!d.ip[0]) { o.text(0, 24, 1, "Ag baglantisi yok"); return; }
  if (strcmp(made, d.ip) != 0) {
    char url[28];
    snprintf(url, sizeof(url), "http://%s", d.ip); // port 80 answers too
    esp_qrcode_config_t cfg = {};
    cfg.display_func = keepQr;
    cfg.max_qrcode_version = 3;
    cfg.qrcode_ecc_level = ESP_QRCODE_ECC_LOW;
    g_qrSize = 0;
    if (esp_qrcode_generate(&cfg, url) == ESP_OK) strlcpy(made, d.ip, sizeof(made));
  }
  g.fillRect(0, 0, 64, 64, SSD1306_WHITE); // a code needs a light frame around it
  const int off = (64 - 2 * g_qrSize) / 2;
  for (int y = 0; y < g_qrSize; ++y)
    for (int x = 0; x < g_qrSize; ++x)
      if (g_qr[y] >> x & 1) g.fillRect(off + 2 * x, off + 2 * y, 2, 2, SSD1306_BLACK);
  o.text(72, 14, 1, "Telefonla");
  o.text(72, 28, 1, "okut");
  o.text(72, 48, 1, "KOKPIT");
}

// false = nothing special for this LCD page: show power
static inline bool render(PdbOled &o) {
  void (*page)(PdbOled &, const MenuData &) = nullptr;
  switch (g_menu.page()) {
    case PG_DENGE:  page = horizon; break;
    case PG_MESAFE: page = distance; break;
    case PG_ADRES:  page = webCode; break;
    default: return false;
  }
  o.beginFrame();
  page(o, g_menu.data());
  o.endFrame();
  return true;
}

} // namespace OledPages

#endif // SENTRY_APP_OLED_PAGES_H
