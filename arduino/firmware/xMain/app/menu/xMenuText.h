// Text from outside (Pi, Wi-Fi name) made fit for the LCD: ASCII only, wrapped to 20 columns.
#ifndef SENTRY_APP_MENU_TEXT_H
#define SENTRY_APP_MENU_TEXT_H

#include "xMenuDraw.h"

namespace LcdText {

// The LCD ROM has no Turkish letters: UTF-8 becomes the nearest ASCII letter, the rest is dropped.
static inline void ascii(const char *in, char *out, size_t n) {
  static const struct { uint16_t utf; char c; } MAP[] = {
    {0xC3A7, 'c'}, {0xC387, 'C'}, {0xC49F, 'g'}, {0xC49E, 'G'}, {0xC4B1, 'i'}, {0xC4B0, 'I'}, {0xC3B6, 'o'}, {0xC396, 'O'},
    {0xC59F, 's'}, {0xC59E, 'S'}, {0xC3BC, 'u'}, {0xC39C, 'U'}, {0xC3A2, 'a'}, {0xC3AE, 'i'}, {0xC3BB, 'u'}, {0xC2B0, '\xDF'}};
  size_t w = 0;
  for (const uint8_t *p = (const uint8_t *)in; *p && w + 1 < n; ++p) {
    if (*p < 0x80) { out[w++] = *p >= 0x20 ? (char)*p : ' '; continue; }
    if ((*p & 0xE0) != 0xC0 || !p[1]) continue; // longer sequences (emoji): dropped byte by byte
    const uint16_t two = (uint16_t)(*p << 8 | p[1]);
    for (const auto &m : MAP) if (m.utf == two) out[w++] = m.c;
    ++p;
  }
  out[w] = '\0';
}

// Word wrap into the four rows; what does not fit is cut off. Returns the rows used.
static inline uint8_t wrap(const char *text, char rows[LCD_H][LCD_W + 1]) {
  uint8_t r = 0;
  while (*text == ' ') ++text;
  while (*text && r < LCD_H) {
    size_t len = strlen(text), take = len;
    if (len > LCD_W) {
      take = LCD_W;
      while (take > 0 && text[take] != ' ') --take;
      if (take == 0) take = LCD_W; // one long word
    }
    memcpy(rows[r], text, take);
    rows[r][take] = '\0';
    ++r;
    text += take;
    while (*text == ' ') ++text;
  }
  for (uint8_t i = r; i < LCD_H; ++i) rows[i][0] = '\0';
  return r;
}

} // namespace LcdText

#endif // SENTRY_APP_MENU_TEXT_H
