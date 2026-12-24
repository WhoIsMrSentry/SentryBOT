// Power board manager (runs in the Core-1 control loop, non-blocking after begin()):
// ADS1115 scan -> filtered V/I -> input power -> source detection -> SoC -> low-battery policy,
// PCF8574 rails + sense inputs + Pi power-button pulses, body fan, PDB OLED page, low-power sleep.
#ifndef SENTRY_APP_POWER_MANAGER_H
#define SENTRY_APP_POWER_MANAGER_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"
#include "../xProtocol.h"
#include "../xNvsStorage.h"
#include "../peripherals/xPdbBus.h"
#include "../peripherals/xPdbOled.h"
#include "../peripherals/xBodyFan.h"
#include "xAlerts.h"
#include "xPowerTypes.h"
#include "xBatteryModel.h"
#include "xPowerSource.h"
#include "xPowerDisplay.h"
#include "xPowerSleep.h"
#if DS18_ENABLED
#include "../peripherals/xDs18b20.h"
extern Ds18b20Manager g_ds18;
#endif

// Implemented in xMain.ino
void triggerSafetyEstop(const __FlashStringHelper *reason);
extern bool g_linkAlive; // host (Pi) heartbeat seen within HEARTBEAT_TIMEOUT_MS

// Intended PCF8574 latch kept in RTC no-init RAM: survives software / watchdog resets and deep
// sleep, so a rail cut by the battery policy stays cut and the Pi rail never glitches on a reset.
#if defined(ARDUINO_ARCH_ESP32)
RTC_NOINIT_ATTR static uint32_t s_pdbLatch;
RTC_NOINIT_ATTR static uint32_t s_pdbLatchTag;
#else
static uint32_t s_pdbLatch;
static uint32_t s_pdbLatchTag;
#endif
static constexpr uint32_t PDB_LATCH_MAGIC = 0x5DB0C0DEUL;

// Power-on or an invalid RTC copy: 0xFF (the PCF power-up state, every rail ON). Pins are not read back.
static inline uint8_t pdbRecallLatch(bool coldBoot) {
  if (coldBoot || s_pdbLatchTag != (PDB_LATCH_MAGIC ^ s_pdbLatch)) return 0xFF;
  return (uint8_t)(s_pdbLatch & 0xFF);
}

static inline void pdbRememberLatch(uint8_t latch) {
  s_pdbLatch = latch;
  s_pdbLatchTag = PDB_LATCH_MAGIC ^ s_pdbLatch;
}

enum PowerRail : uint8_t { PWR_RAIL_PI = PDB_ADS_CH_PI, PWR_RAIL_5V = PDB_ADS_CH_5V, PWR_RAIL_MOTOR = PDB_ADS_CH_MOTOR };

// HP smart-pin ID chip (DS2502-like, family 0x09/0x89) found on the DS18B20 1-Wire bus at boot.
static inline bool pdbHpIdPresent() {
#if PDB_HPID_ENABLED && DS18_ENABLED
  return g_ds18.hpIdSeen();
#else
  return false;
#endif
}

// Hottest body (converters=false) or XL4016 heat-sink (converters=true) temperature; NAN if none.
static inline float pdbMaxTempC(bool converters) {
  float t = NAN;
#if DS18_ENABLED
  for (uint8_t i = 0; i < DS18_SENSOR_COUNT; ++i) {
    if (g_ds18.isConverter(i) != converters) continue;
    float v = g_ds18.tempC(i);
    if (!isnan(v) && (isnan(t) || v > t)) t = v;
  }
#else
  (void)converters;
#endif
  return t;
}

class PowerManager {
public:
  typedef void (*EventSink)(const String &json);
  typedef void (*Hook)();
  void setEventSink(EventSink fn) { _sink = fn; }
  typedef bool (*OledPage)(PdbOled &); // false = it has nothing to show, draw the power page
  void setOledPage(OledPage fn) { _oledPage = fn; }
  void setLowPowerHook(Hook fn) { _lowPowerHook = fn; } // Wi-Fi / LED / LCD off (xMain.ino)
  const PowerSnapshot &snapshot() const { return _snap; }
  bool lowPowerActive() const { return _lowPower; }

  void begin(bool coldBoot) {
    _detector.reset(millis());
    _batt.reset();
    loadZeros();
#if PDB_POWER_ENABLED
    _fan.begin();
    _pcf.begin(PDB_PCF8574_ADDR, railMask(), pdbRecallLatch(coldBoot));
    _ads.begin(PDB_ADS1115_ADDR);
    bootZero(coldBoot);
  #if PDB_OLED_ENABLED
    _oled.begin(PDB_OLED_ADDR);
  #endif
    _lastScanMs = millis();
    publishHw();
    logInit();
#else
    (void)coldBoot;
#endif
  }

  // Woken from the low-battery deep sleep: measure the input only. true = continue the normal boot.
  bool quickResumeCheck() {
    float v = NAN;
    if (_ads.begin(PDB_ADS1115_ADDR)) {
      float mv = 0.0f, sum = 0.0f;
      uint8_t n = 0;
      for (uint8_t k = 0; k < 8; ++k) if (_ads.readBlockingMv(PDB_ADS_CH_VBUS, mv)) { sum += mv; n++; }
      if (n) v = sum / n / 1000.0f * PDB_VBUS_DIVIDER;
    }
    bool resume = !isnan(v) && v >= PdbSleep::resumeVoltage();
    SERIAL_IO.print(F("{\"info\":\"pdb_sleep_check\",\"v_in\":"));
    printJsonNum(SERIAL_IO, v, 2);
    SERIAL_IO.print(F(",\"resume\":"));
    printJsonBool(SERIAL_IO, resume);
    SERIAL_IO.println('}');
    if (resume) PdbSleep::clear();
    return resume;
  }

  void tick(unsigned long now, bool driving) {
#if PDB_POWER_ENABLED
    _pcf.retry();
    if ((unsigned long)(now - _lastSenseMs) >= PDB_SENSE_POLL_MS) {
      _lastSenseMs = now;
      pollSense(now);
    }
    tickAds(now);
    tickPiButton(now);
    tickPiOff(now);
    if ((unsigned long)(now - _lastSlowMs) >= 1000UL) {
      _lastSlowMs = now;
      slowStep(now);
    }
    bool fanPowered = !_lowPower && (!FAN_ON_MOTOR_RAIL || _snap.rail_motor);
    _fan.tick(now, fanPowered, pdbMaxTempC(false), _snap.conv_c);
    _snap.fan_duty = _fan.duty();
    _snap.fan_auto = _fan.isAuto();
    tickOled(now, driving);
    tickLowPower(now);
#else
    (void)now; (void)driving;
#endif
  }

  // --- Commands (return nullptr on success, otherwise an error code) ---
  const char *setMotorRail(bool on) {
    if (!_pcf.ok()) return "pcf_missing";
    if (on && _snap.policy >= PWR_POL_MOTOR_CUT) return "battery_low_latched";
    if (!on) triggerSafetyEstop(F("motor_rail_off"));
    setRail(PDB_PCF_BIT_MOTOR, on);
    return nullptr;
  }

  // Rail off -> power it (the Pi boots on power). Rail on -> one button press wakes a halted Pi;
  // if it does not come back, tickPiWake() power-cycles P1. Never pressed on a running Pi (= shutdown).
  const char *powerOnPi() {
    if (!_pcf.ok()) return "pcf_missing";
    if (_snap.policy >= PWR_POL_SHUTDOWN) return "battery_low_latched";
    _piOffArmed = false;
    _cycleArmed = false;
    if (!_pcf.isHigh(PDB_PCF_BIT_PI)) {
      setRail(PDB_PCF_BIT_PI, true);
      return nullptr;
    }
    if (g_linkAlive) return "pi_running";
    unsigned long now = millis();
    pressPiButton(1, now);
    _wakeArmed = true;
    _wakeAt = now;
    _wakeBaseA = _piAvg;
    return nullptr;
  }

  const char *schedulePiOff(uint32_t delayMs) {
    if (!_pcf.ok()) return "pcf_missing";
    armPiOff(constrain(delayMs, (uint32_t)PDB_PI_OFF_MIN_DELAY_MS, (uint32_t)PDB_PI_OFF_MAX_DELAY_MS), millis());
    return nullptr;
  }

  // The user switches the Pi off: press its button (clean shutdown), cut the rail afterwards.
  const char *shutdownPi() {
    if (!_pcf.ok()) return "pcf_missing";
    startPiShutdown(millis());
    return nullptr;
  }

  // motor: briefly cut P0 (refused while driving); pi: only while its rail is already off;
  // 5v: the caller asserts that rail is unloaded right now.
  const char *calibrate(PowerRail rail, bool driving) {
    if (!_ads.ok()) return "ads_missing";
    bool cutMotor = (rail == PWR_RAIL_MOTOR) && _snap.rail_motor;
    if (cutMotor && (driving || !_pcf.ok())) return driving ? "busy_driving" : "pcf_missing";
    if (rail == PWR_RAIL_PI && _snap.rail_pi) return "pi_rail_on";
    if (cutMotor) {
      _pcf.setBit(PDB_PCF_BIT_MOTOR, false);
      delay(PDB_RAIL_SETTLE_MS);
    }
    bool ok = acceptZero((uint8_t)rail, averageSensorMv((uint8_t)rail));
    if (cutMotor) _pcf.setBit(PDB_PCF_BIT_MOTOR, true);
    _adsStarted = false; // blocking reads above disturbed the scan
    return ok ? nullptr : "zero_out_of_range";
  }

  // New battery type / cell count: judge the source and the charge from scratch.
  void batteryProfileChanged() {
    _detector.reset(millis());
    _batt.reset();
  }
  void setFanAuto() { _fan.setAuto(); }
  void setFanDuty(uint8_t pct) { _fan.setManual(pct); }

private:
  static uint8_t railMask() { return (uint8_t)((1u << PDB_PCF_BIT_MOTOR) | (1u << PDB_PCF_BIT_PI)); }
  static float alpha(unsigned long dtMs, float tauMs) { return BatteryModel::emaAlpha(dtMs, tauMs); }
  static void ema(float &state, float sample, float a) { state = isnan(state) ? sample : state + (sample - state) * a; }

  // True once cond has held continuously for ms (was/since keep the hold state).
  static bool heldFor(bool cond, bool &was, unsigned long &since, unsigned long now, unsigned long ms) {
    if (!cond) {
      was = false;
      return false;
    }
    if (!was) {
      was = true;
      since = now;
    }
    return (unsigned long)(now - since) >= ms;
  }

  // ---------- ACS712 zeros: motor absolute, Pi / 5 V as offsets from it (common mode) ----------
  static const char *offsetKey(uint8_t ch) { return ch == PDB_ADS_CH_PI ? "po0" : "po1"; }
  float zeroFor(uint8_t ch) const { return ch == PDB_ADS_CH_MOTOR ? _zeroMotor : _zeroMotor + _zeroOff[ch]; }

  void publishZeros() {
    for (uint8_t ch = 0; ch < 3; ++ch) _snap.zero_mv[ch] = zeroFor(ch);
  }

  void loadZeros() {
    float v = PDB_ACS712_ZERO_MV;
    if (SentryStorage::loadPowerFloat("pz2", v) && fabsf(v - PDB_ACS712_ZERO_MV) <= PDB_ZERO_MAX_DEV_MV) _zeroMotor = v;
    for (uint8_t ch = 0; ch < 2; ++ch) {
      float off = 0.0f;
      if (SentryStorage::loadPowerFloat(offsetKey(ch), off) && fabsf(off) <= PDB_ZERO_MAX_OFFSET_MV) _zeroOff[ch] = off;
    }
    publishZeros();
  }

  void bootZero(bool coldBoot) {
    if (!_ads.ok() || !_pcf.ok()) return;
    bool motorWas = _pcf.isHigh(PDB_PCF_BIT_MOTOR);
    bool piWas = _pcf.isHigh(PDB_PCF_BIT_PI);
    bool doMotor = PDB_BOOT_ZERO_MOTOR || !motorWas;
    bool doPi = (coldBoot && PDB_BOOT_ZERO_PI_ON_POWERON) || !piWas;
    if (!doMotor && !doPi) return;
    if (doMotor) _pcf.setBit(PDB_PCF_BIT_MOTOR, false);
    if (doPi) _pcf.setBit(PDB_PCF_BIT_PI, false);
    delay(PDB_RAIL_SETTLE_MS);
    if (doMotor) acceptZero(PDB_ADS_CH_MOTOR, averageSensorMv(PDB_ADS_CH_MOTOR)); // first: Pi offset needs it
    if (doPi) acceptZero(PDB_ADS_CH_PI, averageSensorMv(PDB_ADS_CH_PI));
    _pcf.setBit(PDB_PCF_BIT_MOTOR, motorWas);
    _pcf.setBit(PDB_PCF_BIT_PI, piWas);
  }

  float averageSensorMv(uint8_t ch) {
    float sum = 0.0f, mv = 0.0f;
    for (uint8_t k = 0; k < PDB_ZERO_CAL_SAMPLES; ++k) {
      if (!_ads.readBlockingMv(ch, mv)) return NAN;
      sum += mv;
    }
    return sum / PDB_ZERO_CAL_SAMPLES * PDB_ACS712_DIVIDER;
  }

  bool acceptZero(uint8_t ch, float mv) {
    bool motor = (ch == PDB_ADS_CH_MOTOR);
    float off = motor ? 0.0f : mv - _zeroMotor;
    bool ok = !isnan(mv) && (motor ? fabsf(mv - PDB_ACS712_ZERO_MV) <= PDB_ZERO_MAX_DEV_MV : fabsf(off) <= PDB_ZERO_MAX_OFFSET_MV);
    if (!ok) {
      emitZero(F("power_zero_rejected"), ch, mv);
      return false;
    }
    if (motor) {
      if (fabsf(mv - _zeroMotor) > 2.0f) SentryStorage::savePowerFloat("pz2", mv);
      _zeroMotor = mv;
    } else {
      if (fabsf(off - _zeroOff[ch]) > 2.0f) SentryStorage::savePowerFloat(offsetKey(ch), off);
      _zeroOff[ch] = off;
    }
    publishZeros();
    emitZero(F("power_zero"), ch, mv);
    return true;
  }

  // Re-learn a switched rail's zero once it has been off for PDB_IDLE_ZERO_AFTER_MS (non-blocking).
  void idleZero(uint8_t slot, uint8_t ch, bool railOn, unsigned long now) {
    bool idle = !railOn && _pcf.ok() && _ads.ok() && !isnan(_sensorMv[ch]);
    if (!heldFor(idle, _offTiming[slot], _offSince[slot], now, PDB_IDLE_ZERO_AFTER_MS)) {
      _idleZeroed[slot] = false;
      return;
    }
    if (_idleZeroed[slot]) return;
    _idleZeroed[slot] = true;
    acceptZero(ch, _sensorMv[ch]);
  }

  // ---------- ADC scan ----------
  void tickAds(unsigned long now) {
    if (!_ads.ok()) {
      adsLost(now);
      return;
    }
    setFault(PWR_FAULT_ADS, false);
    if (_adsStarted && (unsigned long)(now - _adsStartMs) < PDB_ADS_CONV_MS) return;
    if (_adsStarted) {
      float mv = 0.0f;
      if (_ads.readMv(mv)) _rawMv[_adsCh] = mv;
      else _scanOk = false;
      _adsCh = (uint8_t)((_adsCh + 1) & 0x03);
      if (_adsCh == 0) {
        if (_scanOk) onScan(now); // never feed a scan that contains a failed (stale) channel
        _scanOk = true;
      }
    }
    _adsStarted = _ads.start(_adsCh);
    _adsStartMs = millis(); // stamped after the start write: an early read cannot return the previous channel
  }

  // ADS1115 off the bus: no frozen values, protection is blind -> fault + re-probe.
  void adsLost(unsigned long now) {
    _snap.valid = false;
    _snap.v_in = _snap.i_in = _snap.p_in = NAN;
    _snap.i_pi = _snap.i_5v = _snap.i_motor = NAN;
    setFault(PWR_FAULT_ADS, true);
    if ((unsigned long)(now - _lastProbeMs) < 5000UL) return;
    _lastProbeMs = now;
    _ads.begin(PDB_ADS1115_ADDR);
    _adsStarted = false;
    _adsCh = 0;
    _scanOk = true;
  }

  float acsAmps(uint8_t ch) const {
    float amps = (_rawMv[ch] * PDB_ACS712_DIVIDER - zeroFor(ch)) / PDB_ACS712_MV_PER_A;
    return amps < PDB_ACS_DEADBAND_A ? 0.0f : amps;
  }

  void onScan(unsigned long now) {
    unsigned long dt = min(1000UL, (unsigned long)(now - _lastScanMs));
    _lastScanMs = now;
    float a = alpha(dt, PDB_FILTER_TAU_MS);
    ema(_snap.v_in, _rawMv[PDB_ADS_CH_VBUS] / 1000.0f * PDB_VBUS_DIVIDER, a);
    ema(_snap.i_pi, acsAmps(PDB_ADS_CH_PI), a);
    ema(_snap.i_5v, acsAmps(PDB_ADS_CH_5V), a);
    ema(_snap.i_motor, acsAmps(PDB_ADS_CH_MOTOR), a);
    ema(_piAvg, _snap.i_pi, alpha(dt, PDB_PI_HALT_AVG_MS));
    for (uint8_t ch = 0; ch < 3; ++ch) ema(_sensorMv[ch], _rawMv[ch] * PDB_ACS712_DIVIDER, alpha(dt, 500.0f));
    _snap.valid = _snap.v_in >= PDB_VBUS_MIN_VALID_V;
    float pBuck = (PDB_PI_RAIL_V * _snap.i_pi + PDB_5V_RAIL_V * _snap.i_5v) / PDB_BUCK_EFFICIENCY;
    _snap.p_in = _snap.v_in * _snap.i_motor + pBuck + PDB_UNMEASURED_LOAD_W;
    _snap.i_in = _snap.valid ? _snap.p_in / _snap.v_in : NAN;
    if (!_snap.valid) return;
    _detector.addSample(_snap.v_in, _snap.i_in, dt);
    if (_snap.src == PWR_SRC_BATTERY) _batt.update(_snap.v_in, _snap.i_in, socResistance(), dt, now);
  }

  float socResistance() const {
    float r = _detector.rEst();
    return (!isnan(r) && r >= 0.01f && r <= 0.5f) ? r : PDB_BATT_R_INT_OHM;
  }

  float restVoltage() const { return _snap.v_in + max(0.0f, _snap.i_in) * socResistance(); }

  // ---------- 1 Hz: source, SoC, policy ----------
  void slowStep(unsigned long now) {
    PowerSource prev = _snap.src;
    if (_snap.valid) _detector.update(_snap.v_in, _snap.i_in, pdbHpIdPresent(), now);
    _snap.src = _snap.valid ? _detector.source() : PWR_SRC_UNKNOWN;
    _snap.basis = _snap.valid ? _detector.basis() : PWR_BASIS_NONE;
    _snap.r_est = _detector.rEst();
    _snap.conv_c = pdbMaxTempC(true);
    if (prev == PWR_SRC_BATTERY && _snap.src != PWR_SRC_BATTERY) _batt.reset();
    updateSoc();
    if (prev != _snap.src && _snap.src != PWR_SRC_UNKNOWN) emit("power_source");
    trackProfile(now);
    runPolicy(now);
    tickPiWake(now);
    idleZero(0, PDB_ADS_CH_MOTOR, _snap.rail_motor, now);
    idleZero(1, PDB_ADS_CH_PI, _snap.rail_pi, now);
    publishHw();
  }

  void updateSoc() {
    bool adapter = _snap.src == PWR_SRC_ADAPTER;
    bool batt = _snap.src == PWR_SRC_BATTERY && _batt.valid();
    _snap.soc_valid = adapter || batt;
    _snap.soc = adapter ? 100.0f : (batt ? _batt.soc() : NAN);
    _snap.soc_v = adapter ? 100.0f : (batt ? _batt.socVoltage() : NAN);
    _snap.remaining_mah = batt ? _batt.remainingMah() : NAN;
    _snap.tte_min = batt ? _batt.tteMin() : NAN;
  }

  // ---------- unknown pack: loud warning + conservative generic cut ----------
  bool profileMissingNow() const {
    return !PDB_ASSUME_DC_SUPPLY && battCells() <= 0 && _snap.valid && _snap.src == PWR_SRC_DC;
  }

  void trackProfile(unsigned long now) {
    bool missing = heldFor(profileMissingNow(), _profHeld, _profSince, now, PDB_POLICY_DEBOUNCE_MS);
    if (missing && PDB_GENERIC_CUT_ENABLED && !_snap.generic_cut) armGeneric(restVoltage());
    setFault(PWR_FAULT_PROFILE, missing);
    if (missing && (unsigned long)(now - _lastProfileWarnMs) >= PDB_PROFILE_WARN_PERIOD_MS) {
      _lastProfileWarnMs = now;
      announce(PWR_FAULT_PROFILE); // repeated reminder, not just the first edge
    }
  }

  void armGeneric(float vRest) {
    _snap.generic_cut = true;
    if (vRest <= PDB_GENERIC_12V_CLASS_MAX_V) {
      _genWarnV = PDB_GENERIC_12V_WARN_V;
      _genCutV = PDB_GENERIC_12V_CUT_V;
      _genOffV = PDB_GENERIC_12V_OFF_V;
    } else {
      float cells = (float)constrain((int)ceilf(vRest / PDB_GENERIC_CELL_MAX_V), 4, 6);
      _genWarnV = cells * PDB_GENERIC_CELL_WARN_V;
      _genCutV = cells * PDB_GENERIC_CELL_CUT_V;
      _genOffV = cells * PDB_GENERIC_CELL_OFF_V;
    }
    _snap.generic_off_v = _genOffV;
  }

  static PowerPolicy levelFor(float soc) {
    if (soc <= PDB_SOC_SHUTDOWN_PCT) return PWR_POL_SHUTDOWN;
    if (soc <= PDB_SOC_MOTOR_CUT_PCT) return PWR_POL_MOTOR_CUT;
    if (soc <= PDB_SOC_WARN_PCT) return PWR_POL_WARN;
    return PWR_POL_NORMAL;
  }

  static PowerPolicy levelForVolts(float v, float warnV, float cutV, float offV) {
    if (v <= offV) return PWR_POL_SHUTDOWN;
    if (v <= cutV) return PWR_POL_MOTOR_CUT;
    if (v <= warnV) return PWR_POL_WARN;
    return PWR_POL_NORMAL;
  }

  // Configured battery (not just the prior guess): SoC, lead-acid in rest volts; unknown pack: generic volts.
  PowerPolicy wantedLevel() const {
    if (!_snap.valid) return PWR_POL_NORMAL;
    if (_snap.src == PWR_SRC_BATTERY && _snap.soc_valid && _snap.basis != PWR_BASIS_PRIOR) {
      if (battChemistry() != PDB_CHEM_LEADACID) return levelFor(_snap.soc);
      const float n = (float)battCells();
      return levelForVolts(restVoltage(), n * PDB_LEADACID_WARN_V_CELL, n * PDB_LEADACID_CUT_V_CELL, n * PDB_LEADACID_OFF_V_CELL);
    }
    if (_snap.generic_cut && powerFaultActive(_snap, PWR_FAULT_PROFILE)) {
      return levelForVolts(restVoltage(), _genWarnV, _genCutV, _genOffV);
    }
    return PWR_POL_NORMAL;
  }

  // Latched escalation with a debounce; SHUTDOWN -> PI_OFF happens in tickPiOff.
  void runPolicy(unsigned long now) {
    PowerPolicy want = wantedLevel();
    if (want <= _snap.policy || _snap.policy >= PWR_POL_SHUTDOWN) {
      _policyPending = false;
      return;
    }
    if (!_policyPending) {
      _policyPending = true;
      _policySince = now;
    }
    if ((unsigned long)(now - _policySince) < PDB_POLICY_DEBOUNCE_MS) return;
    _policyPending = false;
    while (_snap.policy < want) enterPolicy((PowerPolicy)(_snap.policy + 1), now);
  }

  void enterPolicy(PowerPolicy level, unsigned long now) {
    _snap.policy = level;
    if (level == PWR_POL_WARN) {
      pushAlert(F("Pil zayif"));
      emit("power_warn");
    } else if (level == PWR_POL_MOTOR_CUT) {
      triggerSafetyEstop(F("battery_low"));
      setRail(PDB_PCF_BIT_MOTOR, false);
      pushAlert(F("Motor kesildi"), 'e');
      emit("power_motor_cut");
    } else if (level == PWR_POL_SHUTDOWN) {
      pushAlert(F("Pi kapaniyor"), 'e');
      emit("power_shutdown");
      if (!_snap.rail_pi) { finishPiOff(); return; }
      startPiShutdown(now);
    }
  }

  void startPiShutdown(unsigned long now) {
    bool running = piLooksRunning();
    if (running) pressPiButton(PDB_PI_BUTTON_PULSES, now); // on a halted Pi a press would boot it
    armPiOff(running ? PDB_PI_SHUTDOWN_GRACE_MS : PDB_PI_HALTED_CUT_MS, now);
  }

  bool piLooksRunning() const { return g_linkAlive || (!isnan(_piAvg) && _piAvg >= PDB_PI_HALT_CURRENT_A); }

  // ---------- fuse / rail diagnostics (2 Hz) ----------
  struct Debounced {
    bool stable;
    bool last;
    uint8_t n;
    bool update(bool v) {
      if (v != last) { last = v; n = 0; }
      if (n < PDB_SENSE_DEBOUNCE) n++;
      if (n >= PDB_SENSE_DEBOUNCE) stable = last;
      return stable;
    }
  };

  void pollSense(unsigned long now) {
    uint8_t port = 0xFF;
    if (!_pcf.ok() || !_pcf.readPort(port)) return;
    _snap.sense_head = _senseHead.update((port >> PDB_PCF_BIT_SENSE_HEAD) & 0x01);
    _snap.sense_pi = _sensePi.update((port >> PDB_PCF_BIT_SENSE_PI) & 0x01);
    _snap.sense_motor = _senseMotor.update((port >> PDB_PCF_BIT_SENSE_MOTOR) & 0x01);
    bool piOn = heldFor(_snap.rail_pi, _piOnHeld, _piOnSince, now, PDB_SENSE_SETTLE_MS);
    bool motorOn = heldFor(_snap.rail_motor, _motorOnHeld, _motorOnSince, now, PDB_SENSE_SETTLE_MS);
    bool motorOff = heldFor(!_snap.rail_motor, _motorOffHeld, _motorOffSince, now, PDB_MOTOR_DECAY_MS);
    setFault(PWR_FAULT_HEAD_FUSE, !_snap.sense_head);            // 5V_SYS is up (we run on it), 5V_HEAD is not
    setFault(PWR_FAULT_PI_FUSE, piOn && !_snap.sense_pi);        // P1 on, 5V1_PI missing
    setFault(PWR_FAULT_MOTOR_FUSE, motorOn && !_snap.sense_motor); // P0 on, VMOT missing: F_12V / switch open
    setFault(PWR_FAULT_MOTOR_STUCK, motorOff && _snap.sense_motor); // P0 off for PDB_MOTOR_DECAY_MS, VMOT still there
  }

  void announce(PowerFault f) {
    emit(powerFaultName(f));
    pushAlert(PowerText::faultShort(f), 'e');
    showToast("GUC ARIZASI", PowerText::faultText(f));
  }

  void setFault(PowerFault f, bool active) {
    if (active == powerFaultActive(_snap, f)) return;
    _snap.faults = active ? (uint8_t)(_snap.faults | (1u << f)) : (uint8_t)(_snap.faults & ~(1u << f));
    if (active) announce(f);
    else emit("power_fault_cleared", powerFaultName(f));
  }

  // ---------- Pi power button (P4, active-low pulses) ----------
  void pressPiButton(uint8_t pulses, unsigned long now) {
    _btnPulses = pulses;
    _btnLow = false;
    _btnNext = now;
  }

  void tickPiButton(unsigned long now) {
    if (_btnPulses == 0 || (long)(now - _btnNext) < 0) return;
    _btnLow = !_btnLow;
    _pcf.setBit(PDB_PCF_BIT_PI_BTN, !_btnLow);
    _btnNext = now + PDB_PI_BUTTON_PULSE_MS;
    if (!_btnLow) _btnPulses--;
  }

  // Wake watch after a button press: heartbeat or a current rise = awake, else power-cycle P1.
  void tickPiWake(unsigned long now) {
    if (_cycleArmed && (long)(now - _cycleOnAt) >= 0) {
      _cycleArmed = false;
      if (_snap.policy < PWR_POL_SHUTDOWN) setRail(PDB_PCF_BIT_PI, true);
    }
    if (!_wakeArmed) return;
    bool rose = !isnan(_wakeBaseA) && !isnan(_piAvg) && (_piAvg - _wakeBaseA) >= PDB_PI_WAKE_RISE_A;
    if (g_linkAlive || rose) {
      _wakeArmed = false;
      return;
    }
    if ((unsigned long)(now - _wakeAt) < PDB_PI_WAKE_TIMEOUT_MS) return;
    _wakeArmed = false;
    setRail(PDB_PCF_BIT_PI, false);
    _cycleArmed = true;
    _cycleOnAt = now + PDB_PI_CYCLE_OFF_MS;
    pushAlert(F("Pi ac/kapa"), 'i');
    emit("power_pi_cycle");
  }

  // ---------- delayed Pi rail cut (policy or power_pi_off) ----------
  void armPiOff(uint32_t delayMs, unsigned long now) {
    _piOffArmed = true;
    _piOffArmedAt = now;
    _piOffAt = now + delayMs;
    _piAvgAtArm = _piAvg;
    _haltTiming = false;
    _wakeArmed = false;
    _cycleArmed = false;
  }

  void tickPiOff(unsigned long now) {
    _snap.pi_off_in_ms = 0;
    if (!_piOffArmed) return;
    bool mayTrustHalt = (unsigned long)(now - _piOffArmedAt) >= PDB_PI_HALT_MIN_WAIT_MS;
    // Optional early cut (timer is primary): long average, offset-free drop AND absolute ceiling.
    bool lowDraw = PDB_PI_HALT_DETECT && !isnan(_piAvg) && !isnan(_piAvgAtArm) &&
                   _piAvg <= PDB_PI_HALT_CURRENT_A && (_piAvgAtArm - _piAvg) >= PDB_PI_HALT_DROP_A;
    if (!lowDraw) _haltTiming = false;
    else if (!_haltTiming) { _haltTiming = true; _haltSince = now; }
    bool halted = mayTrustHalt && _haltTiming && (unsigned long)(now - _haltSince) >= PDB_PI_HALT_CONFIRM_MS;
    long left = (long)(_piOffAt - now);
    if (!halted && left > 0) {
      _snap.pi_off_in_ms = (uint32_t)left;
      return;
    }
    _piOffArmed = false;
    finishPiOff();
  }

  void finishPiOff() {
    setRail(PDB_PCF_BIT_PI, false);
    pushAlert(F("Pi kapandi"), 'i');
    emit("power_pi_off");
    if (_snap.policy != PWR_POL_SHUTDOWN) return; // a host-requested power_pi_off stays awake
    _snap.policy = PWR_POL_PI_OFF;
    enterLowPower(millis());
  }

  // ---------- minimum draw after the battery policy cut the Pi ----------
  void enterLowPower(unsigned long now) {
    if (!PDB_LOWPOWER_ENABLED || _lowPower) return;
    _lowPower = true;
    _lowPowerSince = now;
    _fan.setManual(0);
    pushAlert(F("Az guc modu"));
    if (_lowPowerHook) _lowPowerHook(); // Wi-Fi off, status LED off (xMain.ino)
  }

  void tickLowPower(unsigned long now) {
    if (!_lowPower || (unsigned long)(now - _lowPowerSince) < PDB_SLEEP_AFTER_MS) return;
    _oled.sleep();
    publishHw();
    float offV = _snap.generic_cut ? _genOffV : restVoltage();
    PdbSleep::enter(offV + PDB_SLEEP_RESUME_MARGIN_V);
  }

  // ---------- outputs ----------
  void setRail(uint8_t bit, bool on) {
    _pcf.setBit(bit, on);
    publishHw();
  }

  // Also called from slowStep, so boot-calibration and button-pulse writes are captured.
  void publishHw() {
    if (_pcf.ok()) pdbRememberLatch((uint8_t)(_pcf.latch() | (1u << PDB_PCF_BIT_PI_BTN)));
    _snap.ads_ok = _ads.ok();
    _snap.pcf_ok = _pcf.ok();
    _snap.oled_ok = _oled.ok();
    _snap.rail_motor = !_pcf.ok() || _pcf.isHigh(PDB_PCF_BIT_MOTOR); // PCF absent: hardware default ON
    _snap.rail_pi = !_pcf.ok() || _pcf.isHigh(PDB_PCF_BIT_PI);
  }

  void tickOled(unsigned long now, bool driving) {
    if (!_oled.ok()) return;
    if ((unsigned long)(now - _lastOledMs) >= (_oledGraphic ? OLED_GRAPHIC_MS : PDB_OLED_REFRESH_MS)) {
      _lastOledMs = now;
      _oledGraphic = _oledPage && PowerText::firstFault(_snap) < 0 && _oledPage(_oled); // a fault always shows
      if (!_oledGraphic) renderPowerOled(_oled, _snap);
    }
    _oled.service(now, driving ? PDB_OLED_DRIVE_GAP_MS : PDB_OLED_CHUNK_GAP_MS);
  }

  void emit(const char *name, const char *fault = nullptr) {
    if (!_sink) return;
    StringPrint sp(160);
    sp.print(F("{\"ok\":true,\"event\":\""));
    sp.print(name);
    sp.print('"');
    if (fault) printJsonStr(sp, F("fault"), fault);
    writePowerCompact(sp, _snap);
    printJsonStr(sp, F("basis"), powerBasisName(_snap.basis));
    printJsonStr(sp, F("policy"), powerPolicyName(_snap.policy));
    sp.print('}');
    _sink(sp.str());
  }

  void emitZero(const __FlashStringHelper *name, uint8_t ch, float mv) {
    if (!_sink) return;
    StringPrint sp(96);
    sp.print(F("{\"ok\":true,\"event\":\""));
    sp.print(name);
    sp.print(F("\",\"ch\":"));
    sp.print((int)ch);
    printJsonKey(sp, F("mv"));
    printJsonNum(sp, mv, 1);
    sp.print('}');
    _sink(sp.str());
  }

  void logInit() const {
    SERIAL_IO.print(F("{\"info\":\"pdb_init\",\"ads\":"));
    printJsonBool(SERIAL_IO, _ads.ok());
    SERIAL_IO.print(F(",\"pcf\":"));
    printJsonBool(SERIAL_IO, _pcf.ok());
    SERIAL_IO.print(F(",\"oled\":"));
    printJsonBool(SERIAL_IO, _oled.ok());
    SERIAL_IO.println('}');
  }

  PowerSnapshot _snap;
  PdbAds1115 _ads;
  PdbPcf8574 _pcf;
  PdbOled _oled;
  BodyFan _fan;
  PowerSourceDetector _detector;
  BatteryEstimator _batt;
  EventSink _sink{nullptr};
  OledPage _oledPage{nullptr};
  bool _oledGraphic{false};
  Hook _lowPowerHook{nullptr};

  float _zeroMotor{PDB_ACS712_ZERO_MV};
  float _zeroOff[2] = {0.0f, 0.0f}; // Pi, 5 V offsets from the motor zero

  float _rawMv[4] = {0, 0, 0, 0};
  uint8_t _adsCh{0};
  bool _adsStarted{false};
  bool _scanOk{true};
  unsigned long _adsStartMs{0};
  unsigned long _lastProbeMs{0};
  unsigned long _lastScanMs{0};
  unsigned long _lastSlowMs{0};
  unsigned long _lastOledMs{0};

  bool _policyPending{false};
  unsigned long _policySince{0};

  bool _profHeld{false};
  unsigned long _profSince{0};
  unsigned long _lastProfileWarnMs{0};
  float _genWarnV{NAN}, _genCutV{NAN}, _genOffV{NAN};

  uint8_t _btnPulses{0};
  bool _btnLow{false};
  unsigned long _btnNext{0};

  bool _piOffArmed{false};
  bool _haltTiming{false};
  float _piAvg{NAN};
  float _piAvgAtArm{NAN};
  float _sensorMv[3] = {NAN, NAN, NAN};

  bool _wakeArmed{false};
  bool _cycleArmed{false};
  float _wakeBaseA{NAN};
  unsigned long _wakeAt{0};
  unsigned long _cycleOnAt{0};

  bool _lowPower{false};
  unsigned long _lowPowerSince{0};

  unsigned long _lastSenseMs{0};
  Debounced _senseHead{true, true, 0};
  Debounced _sensePi{true, true, 0};
  Debounced _senseMotor{true, true, 0};
  bool _piOnHeld{false};
  bool _motorOnHeld{false};
  bool _motorOffHeld{false};
  unsigned long _piOnSince{0};
  unsigned long _motorOnSince{0};
  unsigned long _motorOffSince{0};

  bool _offTiming[2] = {false, false};
  bool _idleZeroed[2] = {false, false};
  unsigned long _offSince[2] = {0, 0};
  unsigned long _piOffArmedAt{0};
  unsigned long _piOffAt{0};
  unsigned long _haltSince{0};
};

extern PowerManager g_power;

#endif // SENTRY_APP_POWER_MANAGER_H
