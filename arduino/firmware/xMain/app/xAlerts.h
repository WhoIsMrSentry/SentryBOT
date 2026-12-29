// How any part of the firmware tells the user something (implemented in xMenuBridge.h).
#ifndef SENTRY_APP_ALERTS_H
#define SENTRY_APP_ALERTS_H

#include <Arduino.h>

// One line in the alarm list with the time: ASCII, at most 14 characters.
// kind: 'e' stop, 'w' warning, 'i' information.
void pushAlert(const String &text, char kind = 'w');
// Message over the current LCD page; the page returns after the "Bildirim" time.
void showToast(const char *line1, const char *line2 = "");

#endif // SENTRY_APP_ALERTS_H
