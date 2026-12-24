// Input source detection: HP 19.5 V adapter (regulated: flat under load, no decay) vs battery
// (sags with load, declines over time) vs any other DC supply.
#ifndef SENTRY_APP_POWER_SOURCE_H
#define SENTRY_APP_POWER_SOURCE_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"
#include "xPowerTypes.h"
#include "xBatteryModel.h"

// Exponentially weighted linear regression of V on I: the slope is the source resistance.
class SagEstimator {
public:
  void add(float i, float v, float alpha) {
    double a = 1.0 - (double)alpha;
    _w = _w * a + 1.0;
    _si = _si * a + i;
    _sv = _sv * a + v;
    _sii = _sii * a + (double)i * i;
    _siv = _siv * a + (double)i * v;
  }

  float sigmaI() const {
    double var = variance();
    return var > 0.0 ? (float)sqrt(var) : 0.0f;
  }

  bool valid() const { return sigmaI() >= PDB_SRC_SAG_MIN_SIGMA_A; }

  float resistance() const {
    if (!valid()) return NAN;
    double cov = _siv / _w - (_si / _w) * (_sv / _w);
    return (float)constrain(-cov / variance(), 0.0, 2.0);
  }

private:
  double variance() const {
    if (_w < 2.0) return 0.0;
    double m = _si / _w;
    return _sii / _w - m * m;
  }

  double _w{0}, _si{0}, _sv{0}, _sii{0}, _siv{0};
};

class PowerSourceDetector {
public:
  void reset(unsigned long now) {
    _since = now;
    _score = 0;
    _count = 0;
    _lastTrendMs = now;
    _vSlow = NAN;
    _iSlow = NAN;
    set(PWR_SRC_UNKNOWN, PWR_BASIS_NONE);
  }

  PowerSource source() const { return _src; }
  PowerSrcBasis basis() const { return _basis; }
  float rEst() const { return _sag.resistance(); }

  // Every ADC scan (~25 Hz): feeds the sag regression and the slow trend filters.
  void addSample(float v, float i, unsigned long dtMs) {
    _sag.add(i, v, BatteryModel::emaAlpha(dtMs, 30000.0f));
    float a = BatteryModel::emaAlpha(dtMs, 10000.0f);
    _vSlow = isnan(_vSlow) ? v : _vSlow + (v - _vSlow) * a;
    _iSlow = isnan(_iSlow) ? i : _iSlow + (i - _iSlow) * a;
  }

  // ~1 Hz decision step.
  void update(float v, float i, bool hpId, unsigned long now) {
    // An identified battery stays a battery until power is lost: a pack crossing 19-20 V on its way
    // down must not turn into "adapter" (that would silence the low-battery policy).
    if (_src == PWR_SRC_BATTERY && (_basis == PWR_BASIS_WINDOW || _basis == PWR_BASIS_EVIDENCE)) return;
    if (PDB_SOURCE_FORCE == PDB_SRC_ADAPTER) set(PWR_SRC_ADAPTER, PWR_BASIS_FORCED);
    else if (PDB_SOURCE_FORCE == PDB_SRC_BATTERY) set(PWR_SRC_BATTERY, PWR_BASIS_FORCED);
    else if (hpId) set(PWR_SRC_ADAPTER, PWR_BASIS_HPID);
    else if ((unsigned long)(now - _since) < PDB_SRC_SETTLE_MS) set(PWR_SRC_UNKNOWN, PWR_BASIS_NONE);
    else classify(v, i, now);
  }

private:
  void set(PowerSource s, PowerSrcBasis b) {
    _src = s;
    _basis = b;
  }

  void classify(float v, float i, unsigned long now) {
    bool win = inAdapterWindow(v, i);
    bool batt = inBatteryRange(v, i);
    if (win != batt) { set(win ? PWR_SRC_ADAPTER : PWR_SRC_BATTERY, PWR_BASIS_WINDOW); return; }
    if (!win) { set(PWR_SRC_DC, PWR_BASIS_WINDOW); return; }
    gatherEvidence(now); // voltage fits both: decide on sag + decay
    if (_score >= PDB_SRC_SCORE_DECIDE) set(PWR_SRC_BATTERY, PWR_BASIS_EVIDENCE);
    else if (_score <= -PDB_SRC_SCORE_DECIDE) set(PWR_SRC_ADAPTER, PWR_BASIS_EVIDENCE);
    else if (_basis != PWR_BASIS_EVIDENCE) set(PWR_SRC_ADAPTER, PWR_BASIS_PRIOR);
  }

  float battR() const {
    float r = rEst();
    return isnan(r) ? PDB_BATT_R_INT_OHM : r;
  }

  static bool inAdapterWindow(float v, float i) {
    float vc = v + max(0.0f, i) * PDB_SRC_R_ADAPTER_MAX_OHM;
    return vc >= PDB_ADAPTER_V_MIN && vc <= PDB_ADAPTER_V_MAX;
  }

  bool inBatteryRange(float v, float i) const {
    if (!BatteryModel::configured()) return false;
    float vc = v + max(0.0f, i) * battR();
    return vc >= BatteryModel::packEmptyV() * 0.97f && vc <= BatteryModel::packFullV() * 1.03f;
  }

  // Once a minute: score sag resistance and load-compensated decline (+ = battery).
  void gatherEvidence(unsigned long now) {
    if ((unsigned long)(now - _lastTrendMs) < 60000UL || isnan(_vSlow)) return;
    _lastTrendMs = now;
    float r = rEst();
    if (!isnan(r)) _score += (r >= PDB_SRC_R_BATT_MIN_OHM) ? 1 : (r <= PDB_SRC_R_ADAPTER_MAX_OHM ? -1 : 0);
    pushTrend(_vSlow + max(0.0f, _iSlow) * battR(), _iSlow);
    if (_count >= 4) {
      uint8_t o = (uint8_t)((_head + PDB_TREND_SLOTS - _count + 1) % PDB_TREND_SLOTS);
      bool steadyLoad = fabsf(_ti[_head] - _ti[o]) <= 0.25f;
      float mvPerMin = (_tv[_head] - _tv[o]) * 1000.0f / (float)(_count - 1);
      if (steadyLoad && mvPerMin <= -PDB_SRC_DECAY_MV_PER_MIN) _score += 2;
      else if (steadyLoad && fabsf(mvPerMin) <= PDB_SRC_DECAY_MV_PER_MIN / 3.0f) _score -= 1;
    }
    _score = (int8_t)constrain((int)_score, -10, 10);
  }

  void pushTrend(float v, float i) {
    _head = (uint8_t)((_head + 1) % PDB_TREND_SLOTS);
    _tv[_head] = v;
    _ti[_head] = i;
    if (_count < PDB_TREND_SLOTS) _count++;
  }

  SagEstimator _sag;
  PowerSource _src{PWR_SRC_UNKNOWN};
  PowerSrcBasis _basis{PWR_BASIS_NONE};
  unsigned long _since{0};
  unsigned long _lastTrendMs{0};
  float _vSlow{NAN};
  float _iSlow{NAN};
  float _tv[PDB_TREND_SLOTS] = {0};
  float _ti[PDB_TREND_SLOTS] = {0};
  uint8_t _head{0};
  uint8_t _count{0};
  int8_t _score{0};
};

#endif // SENTRY_APP_POWER_SOURCE_H
