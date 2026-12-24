// Power telemetry snapshot shared by the control task, /state, power_status and the displays.
#ifndef SENTRY_APP_POWER_TYPES_H
#define SENTRY_APP_POWER_TYPES_H

#include <Arduino.h>
#include <math.h>
#include "../xConfig.h"
#include "xBatteryProfile.h"

enum PowerSource : uint8_t { PWR_SRC_UNKNOWN = 0, PWR_SRC_ADAPTER, PWR_SRC_BATTERY, PWR_SRC_DC };
// How the source was decided: forced by config, HP-ID chip, voltage window, sag/decay evidence,
// or only the prior (ambiguous voltage, not enough evidence yet: policy actions stay off).
enum PowerSrcBasis : uint8_t { PWR_BASIS_NONE = 0, PWR_BASIS_FORCED, PWR_BASIS_HPID, PWR_BASIS_WINDOW, PWR_BASIS_EVIDENCE, PWR_BASIS_PRIOR };
enum PowerPolicy : uint8_t { PWR_POL_NORMAL = 0, PWR_POL_WARN, PWR_POL_MOTOR_CUT, PWR_POL_SHUTDOWN, PWR_POL_PI_OFF };
// Hardware faults (bit index in PowerSnapshot::faults). The name is also the event sent to the Pi.
enum PowerFault : uint8_t {
  PWR_FAULT_HEAD_FUSE = 0, // PCF P7 low: F_HEAD blown
  PWR_FAULT_PI_FUSE,       // P1 on, PCF P3 low: F_PI blown
  PWR_FAULT_MOTOR_FUSE,    // P0 on, PCF P2 low: F_12V blown or the switch failed open
  PWR_FAULT_MOTOR_STUCK,   // P0 off for PDB_MOTOR_DECAY_MS, P2 still high: switch failed closed
  PWR_FAULT_ADS,           // ADS1115 gone: no voltage/current readings (protection is blind)
  PWR_FAULT_PROFILE,       // not the adapter and no battery profile: generic cut active
  PWR_FAULT_COUNT
};

struct PowerSnapshot {
  bool ads_ok = false;
  bool pcf_ok = false;
  bool oled_ok = false;
  bool valid = false; // input voltage reading is plausible
  float v_in = NAN;
  float i_in = NAN;
  float p_in = NAN;
  float i_pi = NAN;
  float i_5v = NAN;
  float i_motor = NAN;
  float r_est = NAN; // source resistance from load sag (ohm)
  PowerSource src = PWR_SRC_UNKNOWN;
  PowerSrcBasis basis = PWR_BASIS_NONE;
  bool soc_valid = false;
  float soc = NAN;   // displayed SoC (coulomb-counted when capacity is set)
  float soc_v = NAN; // voltage-curve SoC (load-sag compensated)
  float remaining_mah = NAN;
  float tte_min = NAN; // minutes until the shutdown threshold
  PowerPolicy policy = PWR_POL_NORMAL;
  bool rail_motor = true;
  bool rail_pi = true;
  uint32_t pi_off_in_ms = 0; // 0 = no Pi power cut scheduled
  uint8_t fan_duty = 0;
  bool fan_auto = true;
  float zero_mv[3] = {PDB_ACS712_ZERO_MV, PDB_ACS712_ZERO_MV, PDB_ACS712_ZERO_MV}; // pi, 5v, motor
  bool sense_head = true; // PCF P7: 5V_HEAD present after F_HEAD (debounced)
  bool sense_pi = true;   // PCF P3: 5V1_PI present after F_PI (debounced)
  bool sense_motor = true; // PCF P2: VMOT present after F_12V + ACS712 (debounced)
  bool generic_cut = false;  // unknown pack: conservative voltage cut armed
  float generic_off_v = NAN; // ... its shutdown voltage
  uint8_t faults = 0;     // bit mask of PowerFault
  float conv_c = NAN;     // hottest XL4016 heat-sink probe
};

static inline const char *powerFaultName(uint8_t f) {
  switch (f) {
    case PWR_FAULT_HEAD_FUSE:   return "fuse_head_blown";
    case PWR_FAULT_PI_FUSE:     return "fuse_pi_blown";
    case PWR_FAULT_MOTOR_FUSE:  return "fuse_motor_blown";
    case PWR_FAULT_MOTOR_STUCK: return "motor_switch_stuck";
    case PWR_FAULT_ADS:         return "ads_missing";
    case PWR_FAULT_PROFILE:     return "battery_profile_missing";
    default:                    return "unknown_fault";
  }
}

static inline bool powerFaultActive(const PowerSnapshot &s, uint8_t f) { return (s.faults >> f) & 0x01; }

static inline const char *powerSourceName(PowerSource s) {
  switch (s) {
    case PWR_SRC_ADAPTER: return "adapter";
    case PWR_SRC_BATTERY: return "battery";
    case PWR_SRC_DC:      return "dc";
    default:              return "unknown";
  }
}

static inline const char *powerBasisName(PowerSrcBasis b) {
  switch (b) {
    case PWR_BASIS_FORCED:   return "forced";
    case PWR_BASIS_HPID:     return "hp_id";
    case PWR_BASIS_WINDOW:   return "window";
    case PWR_BASIS_EVIDENCE: return "evidence";
    case PWR_BASIS_PRIOR:    return "prior";
    default:                 return "none";
  }
}

static inline const char *powerPolicyName(PowerPolicy p) {
  switch (p) {
    case PWR_POL_WARN:      return "warn";
    case PWR_POL_MOTOR_CUT: return "motor_cut";
    case PWR_POL_SHUTDOWN:  return "shutdown";
    case PWR_POL_PI_OFF:    return "pi_off";
    default:                return "normal";
  }
}

static inline const char *batteryChemName() {
  if (battCells() <= 0) return "none";
  switch (battChemistry()) {
    case PDB_CHEM_LIFEPO4:  return "lifepo4";
    case PDB_CHEM_LEADACID: return "leadacid";
    default:                return "liion";
  }
}

static inline void printJsonNum(Print &out, float v, uint8_t digits) {
  if (isnan(v) || isinf(v)) out.print(F("null"));
  else out.print(v, digits);
}

static inline void printJsonBool(Print &out, bool v) { out.print(v ? F("true") : F("false")); }

static inline void printJsonKey(Print &out, const __FlashStringHelper *key) {
  out.print(',');
  out.print('"');
  out.print(key);
  out.print(F("\":"));
}

static inline void printJsonStr(Print &out, const __FlashStringHelper *key, const char *val) {
  printJsonKey(out, key);
  out.print('"');
  out.print(val);
  out.print('"');
}

// Single source of truth for the power JSON object (power_status, /state, telemetry).
static inline void writePowerJson(Print &out, const PowerSnapshot &s) {
  out.print(F("{\"valid\":"));
  printJsonBool(out, s.valid);
  printJsonStr(out, F("src"), powerSourceName(s.src));
  printJsonStr(out, F("basis"), powerBasisName(s.basis));
  printJsonKey(out, F("v_in"));    printJsonNum(out, s.v_in, 2);
  printJsonKey(out, F("i_in"));    printJsonNum(out, s.i_in, 2);
  printJsonKey(out, F("p_in"));    printJsonNum(out, s.p_in, 1);
  printJsonKey(out, F("i_pi"));    printJsonNum(out, s.i_pi, 2);
  printJsonKey(out, F("i_5v"));    printJsonNum(out, s.i_5v, 2);
  printJsonKey(out, F("i_motor")); printJsonNum(out, s.i_motor, 2);
  printJsonKey(out, F("r_est"));   printJsonNum(out, s.r_est, 3);
  printJsonKey(out, F("soc_valid")); printJsonBool(out, s.soc_valid);
  printJsonKey(out, F("soc"));     printJsonNum(out, s.soc, 1);
  printJsonKey(out, F("soc_v"));   printJsonNum(out, s.soc_v, 1);
  printJsonKey(out, F("remaining_mah")); printJsonNum(out, s.remaining_mah, 0);
  printJsonKey(out, F("tte_min")); printJsonNum(out, s.tte_min, 0);
  printJsonStr(out, F("policy"), powerPolicyName(s.policy));
  printJsonKey(out, F("adapter_w")); out.print((int)PDB_ADAPTER_W);
  out.print(F(",\"batt\":{\"chem\":\""));
  out.print(batteryChemName());
  out.print(F("\",\"cells\":"));
  out.print((int)battCells());
  out.print(F(",\"cap_mah\":"));
  out.print((long)battCapacityMah());
  out.print(F(",\"generic\":"));
  printJsonBool(out, s.generic_cut);
  printJsonKey(out, F("generic_off_v")); printJsonNum(out, s.generic_off_v, 2);
  out.print(F("},\"rails\":{\"motor\":"));
  printJsonBool(out, s.rail_motor);
  out.print(F(",\"pi\":"));
  printJsonBool(out, s.rail_pi);
  out.print('}');
  printJsonKey(out, F("pi_off_in_ms")); out.print((unsigned long)s.pi_off_in_ms);
  out.print(F(",\"zero_mv\":["));
  for (uint8_t k = 0; k < 3; ++k) {
    if (k) out.print(',');
    printJsonNum(out, s.zero_mv[k], 1);
  }
  out.print(']');
  out.print(F(",\"fan\":{\"duty\":"));
  out.print((int)s.fan_duty);
  out.print(F(",\"auto\":"));
  printJsonBool(out, s.fan_auto);
  out.print(F("},\"sense\":{\"head\":"));
  printJsonBool(out, s.sense_head);
  out.print(F(",\"pi\":"));
  printJsonBool(out, s.sense_pi);
  out.print(F(",\"motor\":"));
  printJsonBool(out, s.sense_motor);
  out.print(F("},\"faults\":{"));
  for (uint8_t f = 0; f < PWR_FAULT_COUNT; ++f) {
    if (f) out.print(',');
    out.print('"');
    out.print(powerFaultName(f));
    out.print(F("\":"));
    printJsonBool(out, powerFaultActive(s, f));
  }
  out.print('}');
  printJsonKey(out, F("conv_c")); printJsonNum(out, s.conv_c, 1);
  out.print(F(",\"hw\":{\"ads\":"));
  printJsonBool(out, s.ads_ok);
  out.print(F(",\"pcf\":"));
  printJsonBool(out, s.pcf_ok);
  out.print(F(",\"oled\":"));
  printJsonBool(out, s.oled_ok);
  out.print(F("}}"));
}

// Compact keys appended to the high-rate telemetry stream.
static inline void writePowerCompact(Print &out, const PowerSnapshot &s) {
  printJsonStr(out, F("src"), powerSourceName(s.src));
  printJsonKey(out, F("v_in")); printJsonNum(out, s.v_in, 2);
  printJsonKey(out, F("p_in")); printJsonNum(out, s.p_in, 1);
  printJsonKey(out, F("soc"));  printJsonNum(out, s.soc_valid ? s.soc : NAN, 1);
}

#endif // SENTRY_APP_POWER_TYPES_H
