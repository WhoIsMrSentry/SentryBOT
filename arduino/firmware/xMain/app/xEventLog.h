// Event log that survives a restart: text files on the FFat partition, downloaded with GET /log.
// Any task may add a line (it never waits); the web task writes them while the wheels stand still,
// because a flash erase stops both cores for some milliseconds.
#ifndef SENTRY_APP_EVENT_LOG_H
#define SENTRY_APP_EVENT_LOG_H

#include <Arduino.h>
#include <FFat.h>
#include <WebServer.h>
#include "xClock.h"

class EventLog {
public:
  void begin() { _queue = xQueueCreate(EVENT_LOG_QUEUE, sizeof(Line)); }

  void add(const char *text) {
    if (!_queue) return;
    Line l{time(nullptr), millis(), {}};
    strlcpy(l.text, text, sizeof(l.text));
    if (xQueueSend(_queue, &l, 0) != pdTRUE) ++_lost;
  }

  void tick(unsigned long now, bool driving) {
    if (!_queue || driving || (now - _lastMs) < EVENT_LOG_WRITE_MS || !uxQueueMessagesWaiting(_queue)) return;
    _lastMs = now;
    if (!mount()) return;
    rotate();
    File f = FFat.open(NOW, FILE_APPEND);
    if (!f) return;
    Line l;
    while (xQueueReceive(_queue, &l, 0) == pdTRUE) writeLine(f, l);
    if (_lost) f.printf("(%lu satir kayit edilemedi)\n", (unsigned long)_lost);
    _lost = 0;
    f.close();
  }

  // Older file first, so the text reads in time order.
  void send(WebServer &ctx) {
    if (!mount()) { ctx.send(503, "application/json", "{\"ok\":false,\"error\":\"no_log_storage\"}"); return; }
    size_t total = 0;
    for (const char *path : {OLD, NOW}) total += sizeOf(path);
    ctx.setContentLength(total);
    ctx.send(200, "text/plain; charset=utf-8", "");
    for (const char *path : {OLD, NOW}) sendFile(ctx, path);
  }

private:
  struct Line { time_t at; uint32_t ms; char text[EVENT_LOG_LINE]; };
  static constexpr const char *NOW = "/events.txt";
  static constexpr const char *OLD = "/events.old";

  bool mount() {
    if (_state == 0) _state = FFat.begin(true) ? 1 : -1; // formatted on the very first start
    return _state > 0;
  }

  static size_t sizeOf(const char *path) {
    if (!FFat.exists(path)) return 0;
    File f = FFat.open(path, FILE_READ);
    const size_t n = f ? f.size() : 0;
    f.close();
    return n;
  }

  static void rotate() {
    if (sizeOf(NOW) < EVENT_LOG_MAX_BYTES) return;
    FFat.remove(OLD);
    FFat.rename(NOW, OLD);
  }

  static void writeLine(File &f, const Line &l) {
    char when[24];
    tm lt;
    if (l.at >= Clock::VALID_FROM && localtime_r(&l.at, &lt)) strftime(when, sizeof(when), "%Y-%m-%d %H:%M:%S", &lt);
    else snprintf(when, sizeof(when), "+%lus", (unsigned long)(l.ms / 1000UL)); // clock not known yet: time since start
    f.printf("%s  %s\n", when, l.text);
  }

  static void sendFile(WebServer &ctx, const char *path) {
    if (!FFat.exists(path)) return;
    File f = FFat.open(path, FILE_READ);
    char buf[512];
    for (size_t n; f && (n = f.read((uint8_t *)buf, sizeof(buf))) > 0;) ctx.sendContent(buf, n);
    f.close();
  }

  QueueHandle_t _queue{nullptr};
  unsigned long _lastMs{0};
  volatile uint32_t _lost{0};
  int8_t _state{0}; // 0 not tried, 1 mounted, -1 failed
};

extern EventLog g_eventLog; // xMain.ino

#endif // SENTRY_APP_EVENT_LOG_H
