// Battery state of charge: per-chemistry rest-voltage (OCV) curves with load-sag compensation,
// optional coulomb counting (capacity setting > 0) and a time-to-shutdown estimate.
#ifndef SENTRY_APP_BATTERY_MODEL_H
#define SENTRY_APP_BATTERY_MODEL_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"
#include "xBatteryProfile.h"

struct OcvPoint {
  uint16_t mv; // per-cell rest voltage, descending
  uint8_t pct;
};

// Typical resting curves (25 C, after ~30 min without load).
static const OcvPoint OCV_LIION[] = {
  {4200, 100}, {4100, 90}, {4000, 80}, {3920, 70}, {3850, 60}, {3790, 50}, {3740, 40},
  {3700, 30}, {3650, 20}, {3550, 10}, {3450, 5}, {3300, 2}, {3000, 0}};
static const OcvPoint OCV_LIFEPO4[] = {
  {3400, 100}, {3350, 90}, {3320, 80}, {3300, 70}, {3270, 60}, {3260, 50}, {3250, 40},
  {3220, 30}, {3200, 20}, {3000, 10}, {2800, 5}, {2500, 0}};
// Lead-acid: 0 % = 1.967 V/cell (11.8 V rest on 12 V), the usable floor; deeper discharge
// shortens its life. The policy for lead-acid uses PDB_LEADACID_*_V_CELL volts, not SoC.
static const OcvPoint OCV_LEADACID[] = {
  {2122, 100}, {2103, 88}, {2083, 75}, {2062, 61}, {2040, 47}, {2017, 32}, {1993, 17},
  {1967, 0}};

namespace BatteryModel {

static inline const OcvPoint *curve(uint8_t &n) {
  switch (battChemistry()) {
    case PDB_CHEM_LIFEPO4:  n = sizeof(OCV_LIFEPO4) / sizeof(OCV_LIFEPO4[0]);   return OCV_LIFEPO4;
    case PDB_CHEM_LEADACID: n = sizeof(OCV_LEADACID) / sizeof(OCV_LEADACID[0]); return OCV_LEADACID;
    default:                n = sizeof(OCV_LIION) / sizeof(OCV_LIION[0]);       return OCV_LIION;
  }
}

static inline bool configured() { return battCells() > 0; }

static inline float packFullV() {
  uint8_t n = 0;
  return curve(n)[0].mv * (float)battCells() / 1000.0f;
}

static inline float packEmptyV() {
  uint8_t n = 0;
  const OcvPoint *c = curve(n);
  return c[n - 1].mv * (float)battCells() / 1000.0f;
}

// Piecewise-linear SoC (%) from a per-cell rest voltage.
static inline float socFromCellMv(float mv) {
  uint8_t n = 0;
  const OcvPoint *c = curve(n);
  if (mv >= c[0].mv) return 100.0f;
  for (uint8_t i = 1; i < n; ++i) {
    if (mv >= c[i].mv) {
      float k = (mv - c[i].mv) / (float)(c[i - 1].mv - c[i].mv);
      return c[i].pct + k * (float)(c[i - 1].pct - c[i].pct);
    }
  }
  return 0.0f;
}

// Pack SoC from a terminal voltage under load: add back the I*R sag first.
static inline float socFromPack(float vIn, float iIn, float rInt) {
  if (!configured()) return NAN;
  float vRest = vIn + max(0.0f, iIn) * rInt;
  return socFromCellMv(vRest * 1000.0f / (float)battCells());
}

static inline float emaAlpha(unsigned long dtMs, float tauMs) {
  return tauMs <= 0.0f ? 1.0f : (float)dtMs / (tauMs + (float)dtMs);
}

} // namespace BatteryModel

class BatteryEstimator {
public:
  void reset() {
    _socV = _soc = _remMah = NAN;
    _iAvg = 0.0f;
    _trendCount = 0;
    _lastTrendMs = 0;
  }

  bool valid() const { return !isnan(_soc); }
  float soc() const { return _soc; }
  float socVoltage() const { return _socV; }
  float remainingMah() const { return _remMah; }

  void update(float vIn, float iIn, float rInt, unsigned long dtMs, unsigned long now) {
    float s = BatteryModel::socFromPack(vIn, iIn, rInt);
    if (isnan(s)) return;
    _socV = isnan(_socV) ? s : _socV + (s - _socV) * BatteryModel::emaAlpha(dtMs, PDB_SOC_TAU_MS);
    _iAvg += (iIn - _iAvg) * BatteryModel::emaAlpha(dtMs, 60000.0f);
    _soc = (battCapacityMah() > 0) ? countCoulombs(iIn, dtMs) : _socV;
    pushTrend(now);
  }

  // Minutes until the shutdown threshold; NAN until it can be estimated.
  float tteMin() const {
    if (!valid()) return NAN;
    float headroom = _soc - (float)PDB_SOC_SHUTDOWN_PCT;
    if (headroom <= 0.0f) return 0.0f;
    if (battCapacityMah() > 0 && _iAvg > 0.05f) {
      return headroom / 100.0f * battCapacityMah() / (_iAvg * 1000.0f) * 60.0f;
    }
    if (_trendCount < 3) return NAN;
    float slope = (_trend[newest()] - _trend[oldest()]) / (float)(_trendCount - 1); // %/min
    return slope < -0.01f ? headroom / -slope : NAN;
  }

private:
  float countCoulombs(float iIn, unsigned long dtMs) {
    const float cap = battCapacityMah();
    if (isnan(_remMah)) _remMah = _socV / 100.0f * cap;
    _remMah -= iIn * 1000.0f * (float)dtMs / 3600000.0f;
    float tauS = (fabsf(iIn) < PDB_SOC_REST_CURRENT_A) ? PDB_SOC_CC_REST_CORRECT_S : PDB_SOC_CC_CORRECT_S;
    float k = min(1.0f, (float)dtMs / 1000.0f / tauS);
    _remMah += (_socV / 100.0f * cap - _remMah) * k; // slow pull toward the OCV estimate
    _remMah = constrain(_remMah, 0.0f, cap);
    return _remMah / cap * 100.0f;
  }

  void pushTrend(unsigned long now) {
    if (_trendCount > 0 && (unsigned long)(now - _lastTrendMs) < 60000UL) return;
    _lastTrendMs = now;
    _head = (uint8_t)((_head + 1) % PDB_TREND_SLOTS);
    _trend[_head] = _soc;
    if (_trendCount < PDB_TREND_SLOTS) _trendCount++;
  }

  uint8_t newest() const { return _head; }
  uint8_t oldest() const { return (uint8_t)((_head + PDB_TREND_SLOTS - _trendCount + 1) % PDB_TREND_SLOTS); }

  float _socV{NAN};
  float _soc{NAN};
  float _remMah{NAN};
  float _iAvg{0.0f};
  float _trend[PDB_TREND_SLOTS] = {0};
  uint8_t _head{0};
  uint8_t _trendCount{0};
  unsigned long _lastTrendMs{0};
};

#endif // SENTRY_APP_BATTERY_MODEL_H
