// Local time: SNTP while Wi-Fi has internet, else the Pi's clock ("time_set"). Unknown until then.
#ifndef SENTRY_APP_CLOCK_H
#define SENTRY_APP_CLOCK_H

#include <Arduino.h>
#include <esp_sntp.h>
#include <sys/time.h>
#include <time.h>
#include "xSettings.h"

namespace Clock {

static constexpr time_t VALID_FROM = 1735689600; // 2025-01-01: anything older is "never set"

static volatile bool g_fromNetwork = false;
static inline void onNetworkTime(timeval *) { g_fromNetwork = true; }

static inline bool known() { return time(nullptr) >= VALID_FROM; }

static inline void begin() {
  setenv("TZ", CLOCK_TZ, 1);
  tzset();
}

// Web task: (re)start or stop SNTP when the link or the setting changes.
static inline void tickNetwork(bool online) {
  static bool running = false;
  const bool want = online && g_settings.on(SET_NTP);
  if (want == running) return;
  running = want;
  if (want) {
    esp_sntp_set_time_sync_notification_cb(onNetworkTime);
    configTzTime(CLOCK_TZ, NTP_SERVER_1, NTP_SERVER_2);
  } else {
    esp_sntp_stop();
    g_fromNetwork = false;
  }
}

// Clock of the Pi; ignored once the network has set the time.
static inline bool setFromHost(double epoch) {
  if (epoch < (double)VALID_FROM) return false;
  if (g_fromNetwork) return true;
  timeval tv = {(time_t)epoch, 0};
  return settimeofday(&tv, nullptr) == 0;
}

static inline bool hm(int8_t &h, int8_t &m) {
  if (!known()) { h = -1; m = 0; return false; }
  time_t t = time(nullptr);
  tm lt;
  localtime_r(&t, &lt);
  h = (int8_t)lt.tm_hour;
  m = (int8_t)lt.tm_min;
  return true;
}

// "14:02" or "--:--"
static inline void text(char out[6]) {
  int8_t h, m;
  if (hm(h, m)) snprintf(out, 6, "%02u:%02u", (unsigned)h % 100, (unsigned)m % 100);
  else strcpy(out, "--:--");
}

} // namespace Clock

#endif // SENTRY_APP_CLOCK_H
