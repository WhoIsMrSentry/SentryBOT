// One gate for every wheel command, whoever asks (Pi, web cockpit, IR remote).
#ifndef SENTRY_APP_MOTION_H
#define SENTRY_APP_MOTION_H

#include <Arduino.h>
#include "../xConfig.h"
#include "../xRobot.h"
#include "xPowerManager.h"

extern Robot robot;
extern bool g_avoidReversing; // xMain.ino: the obstacle reverse is running

// Can the wheels turn at all? null = yes.
static inline const char *wheelGate() {
  if (robot.isEstopped()) return "estopped";
  if (!g_power.snapshot().rail_motor) return "motor_rail_off";
  if (powerFaultActive(g_power.snapshot(), PWR_FAULT_MOTOR_FUSE)) return "motor_fuse_blown";
  return nullptr;
}

// Why a wheel motion cannot act (null = it can). sit = switch to the driving mode first.
static inline const char *motionGate(bool sit) {
  if (robot.isEstopped()) return "estopped";
  if (sit) robot.setModeSit();
  if (robot.getMode() != MODE_SKATE) return "not_in_sit_mode";
  return wheelGate();
}

// Skate drive with an optional dead-man. A repeated "forward" may not cancel the obstacle reverse.
static inline const char *requestDrive(float v, float turn, unsigned long ttlMs, bool sit) {
  if (v == 0.0f && turn == 0.0f) {
    robot.stopMotion();
    return nullptr;
  }
  const char *why = motionGate(sit);
  if (why) return why;
  if (g_avoidReversing) return "avoiding_obstacle";
  robot.setDriveCmd(v, turn, ttlMs);
  return nullptr;
}

#endif // SENTRY_APP_MOTION_H
