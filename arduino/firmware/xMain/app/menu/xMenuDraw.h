// LCD drawing helpers: 20x4 text frame, custom glyphs, centred rows, bars, graphs, big digits.
// Plain C++ (no Arduino) so tests/firmware_host can render every page on the PC.
#ifndef SENTRY_APP_MENU_DRAW_H
#define SENTRY_APP_MENU_DRAW_H

#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

// Glyph bytes inside a frame. 0x80.. is unused by the HD44780 ROM; LcdDisplay maps the glyphs a
// frame really uses to the 8 CGRAM slots.
#define G_BAT   "\x80"
#define G_TMP   "\x81"
#define G_WIFI  "\x82"
#define G_EYE   "\x83"
#define G_MOVE  "\x84"
#define G_HEAD  "\x85"
#define G_NOTE  "\x86"
#define G_NET   "\x87"
#define G_BOLT  "\x88"
#define G_GEAR  "\x89"
#define G_DIAG  "\x8a"
#define G_WARN  "\x8b"
#define G_UP    "\x8c"
#define G_DN    "\x8d"
#define G_P1    "\x8e"
#define G_P2    "\x8f"
#define G_P3    "\x90"
#define G_P4    "\x91"
#define G_V1    "\x92"
#define G_V2    "\x93"
#define G_V3    "\x94"
#define G_V4    "\x95"
#define G_V5    "\x96"
#define G_V6    "\x97"
#define G_V7    "\x98"
#define G_BU    "\x99"
#define G_BL    "\x9a"
#define G_BUM   "\x9b"
#define G_BLM   "\x9c"
#define G_ETL   "\x9d"
#define G_ETR   "\x9e"
#define G_EBL   "\x9f"
#define G_EBR   "\xa0"
// Characters the ROM already has.
#define G_FULL  "\xff"
#define G_RIGHT "\x7e"
#define G_LEFT  "\x7f"
#define G_DEG   "\xdf"

static constexpr uint8_t LCD_GLYPH_FIRST = 0x80;
static constexpr uint8_t LCD_GLYPH_COUNT = 33;
static constexpr uint8_t LCD_W = 20;
static constexpr uint8_t LCD_H = 4;

static const uint8_t LCD_GLYPHS[LCD_GLYPH_COUNT][8] = {
  {14, 27, 17, 17, 31, 31, 31, 31}, // G_BAT
  { 4, 10, 10, 14, 14, 31, 31, 14}, // G_TMP
  { 1,  1,  5,  5, 21, 21, 21, 21}, // G_WIFI
  { 0, 14, 17, 21, 17, 14,  0,  0}, // G_EYE
  { 4, 14, 31,  4,  4, 31, 14,  4}, // G_MOVE
  {14, 31, 21, 31, 17, 31, 14,  0}, // G_HEAD
  { 2,  3,  2,  2, 14, 30, 12,  0}, // G_NOTE
  { 0, 14, 17,  4, 10,  0,  4,  0}, // G_NET
  { 2,  4,  8, 31,  2,  4,  8,  0}, // G_BOLT
  { 0, 21, 14, 27, 14, 21,  0,  0}, // G_GEAR
  { 0, 10, 31, 31, 14,  4,  0,  0}, // G_DIAG
  { 4,  4, 14, 10, 14, 27, 31,  0}, // G_WARN
  { 4, 14, 21,  4,  4,  4,  4,  0}, // G_UP
  { 4,  4,  4,  4, 21, 14,  4,  0}, // G_DN
  {16, 16, 16, 16, 16, 16, 16, 16}, // G_P1
  {24, 24, 24, 24, 24, 24, 24, 24}, // G_P2
  {28, 28, 28, 28, 28, 28, 28, 28}, // G_P3
  {30, 30, 30, 30, 30, 30, 30, 30}, // G_P4
  { 0,  0,  0,  0,  0,  0,  0, 31}, // G_V1
  { 0,  0,  0,  0,  0,  0, 31, 31}, // G_V2
  { 0,  0,  0,  0,  0, 31, 31, 31}, // G_V3
  { 0,  0,  0,  0, 31, 31, 31, 31}, // G_V4
  { 0,  0,  0, 31, 31, 31, 31, 31}, // G_V5
  { 0,  0, 31, 31, 31, 31, 31, 31}, // G_V6
  { 0, 31, 31, 31, 31, 31, 31, 31}, // G_V7
  {31, 31,  0,  0,  0,  0,  0,  0}, // G_BU
  { 0,  0,  0,  0,  0,  0, 31, 31}, // G_BL
  {31, 31,  0,  0,  0,  0,  0, 31}, // G_BUM
  {31,  0,  0,  0,  0,  0, 31, 31}, // G_BLM
  { 1,  7, 15, 15, 31, 31, 31, 31}, // G_ETL
  {16, 28, 30, 30, 31, 31, 31, 31}, // G_ETR
  {31, 31, 31, 31, 15, 15,  7,  1}, // G_EBL
  {31, 31, 31, 31, 30, 30, 28, 16}, // G_EBR
};

struct LcdFrame {
  char row[LCD_H][LCD_W + 1];
  LcdFrame() { clear(); }
  void clear() { for (uint8_t r = 0; r < LCD_H; ++r) blank(r); }
  void blank(uint8_t r) { memset(row[r], ' ', LCD_W); row[r][LCD_W] = 0; }
};

namespace Draw {

static uint16_t g_overflow = 0; // rows that had to be cut (the host test requires 0)

typedef char Buf[48];

static inline float clamp01(float v) { return isnan(v) || v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v); }

// Centred row; an odd rest goes to the right.
static inline void mid(LcdFrame &f, uint8_t r, const char *s) {
  size_t len = strlen(s);
  if (len > LCD_W) { ++g_overflow; len = LCD_W; }
  f.blank(r);
  memcpy(f.row[r] + (LCD_W - len) / 2, s, len);
}

static inline void midf(LcdFrame &f, uint8_t r, const char *fmt, ...) __attribute__((format(printf, 3, 4)));
static inline void midf(LcdFrame &f, uint8_t r, const char *fmt, ...) {
  Buf b;
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(b, sizeof(b), fmt, ap);
  va_end(ap);
  mid(f, r, b);
}

static inline void title(LcdFrame &f, const char *t, const char *extra) { midf(f, 0, *extra ? "%s  %s" : "%s%s", t, extra); }

// Selected rows carry an arrow at both ends, the text stays centred between them.
static inline void selectable(LcdFrame &f, uint8_t r, bool on, const char *s) {
  mid(f, r, s);
  if (!on) return;
  if (strlen(s) > LCD_W - 2) ++g_overflow;
  f.row[r][0] = G_RIGHT[0];
  f.row[r][LCD_W - 1] = G_LEFT[0];
}

// n cells, 5 steps per cell.
static inline char *bar(char *out, float v, uint8_t n) {
  static const char part[] = " " G_P1 G_P2 G_P3 G_P4;
  int c = (int)lroundf(clamp01(v) * n * 5);
  for (uint8_t i = 0; i < n; ++i) {
    int k = c - i * 5;
    out[i] = k >= 5 ? G_FULL[0] : part[k < 0 ? 0 : k];
  }
  out[n] = 0;
  return out;
}

// "[####  ]"
static inline char *gauge(char *out, float v, uint8_t n) {
  out[0] = '[';
  bar(out + 1, v, n);
  out[n + 1] = ']';
  out[n + 2] = 0;
  return out;
}

static inline char *slider(char *out, float v, uint8_t n, char middle = '-') {
  memset(out, '-', n);
  out[n] = 0;
  out[n / 2] = middle;
  out[(int)lroundf(clamp01(v) * (n - 1))] = G_FULL[0];
  return out;
}

// Two rows of 8 steps each.
static inline void graph(LcdFrame &f, uint8_t r, const float *v, uint8_t n, float lo, float hi) {
  static const char part[] = " " G_V1 G_V2 G_V3 G_V4 G_V5 G_V6 G_V7;
  f.blank(r);
  f.blank(r + 1);
  if (n > LCD_W) n = LCD_W;
  const uint8_t left = (LCD_W - n) / 2;
  for (uint8_t i = 0; i < n; ++i) {
    if (isnan(v[i])) continue;
    int h = (int)lroundf(clamp01((v[i] - lo) / (hi - lo)) * 16);
    if (h < 1) h = 1;
    f.row[r][left + i] = h >= 16 ? G_FULL[0] : part[h <= 8 ? 0 : h - 8];
    f.row[r + 1][left + i] = h >= 8 ? G_FULL[0] : part[h];
  }
}

// Digits 3 cells wide, 2 rows high. F = full, U/L = upper/lower bar, M/N = upper+middle / lower+middle.
static inline char *big(char *out, const char *digits, uint8_t half) {
  static const char *const SHAPE[10][2] = {
    {"FUF", "FLF"}, {"UF ", "LFL"}, {"MMF", "FNN"}, {"MMF", "NNF"}, {"FLF", "  F"},
    {"FMM", "NNF"}, {"FMM", "FNF"}, {"UUF", "  F"}, {"FMF", "FNF"}, {"FMF", "NNF"}};
  char *p = out;
  for (const char *d = digits; *d; ++d) {
    if (d != digits) *p++ = ' ';
    const char *s = (*d >= '0' && *d <= '9') ? SHAPE[*d - '0'][half] : (half ? "   " : "LLL");
    for (uint8_t i = 0; i < 3; ++i) {
      switch (s[i]) {
        case 'F': *p++ = G_FULL[0]; break;
        case 'U': *p++ = G_BU[0]; break;
        case 'L': *p++ = G_BL[0]; break;
        case 'M': *p++ = G_BUM[0]; break;
        case 'N': *p++ = G_BLM[0]; break;
        default: *p++ = ' ';
      }
    }
  }
  *p = 0;
  return out;
}

static inline void bigNumber(LcdFrame &f, uint8_t r, const char *digits) {
  Buf b;
  mid(f, r, big(b, digits, 0));
  mid(f, r + 1, big(b, digits, 1));
}

// "15.6", or "--" while the value is unknown.
static inline char *num(char *out, float v, uint8_t dec) {
  if (isnan(v)) strcpy(out, "--");
  else snprintf(out, 12, "%.*f", dec, (double)v);
  return out;
}

} // namespace Draw

#endif // SENTRY_APP_MENU_DRAW_H
