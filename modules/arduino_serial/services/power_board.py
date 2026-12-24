"""Power board (PDB) helpers: telemetry, rail switching, Pi power-off, ACS712 zeroing, body fan."""

from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from ..contract import (
    active_power_faults,
    build_fan_cmd,
    build_i2c_scan_cmd,
    build_power_cal_cmd,
    build_power_pi_off_cmd,
    build_power_rail_cmd,
    build_power_status_cmd,
    validate_arduino_payload,
    validate_power_telemetry,
)


class PowerBoardMixin:
    request: Callable[..., Dict[str, Any]]

    def _power_request(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        err = validate_arduino_payload(payload)
        if err:
            raise ValueError(err)
        return self.request(payload)

    def get_power(self) -> Dict[str, Any]:
        """Input V/I/W, rail currents, detected source, SoC and policy state from the ESP32-S3."""
        resp = self._power_request(build_power_status_cmd())
        power = resp.get("power") if isinstance(resp, dict) else None
        err = validate_power_telemetry(power)
        result: Dict[str, Any] = {
            "ok": bool(resp.get("ok")) and err is None,
            "power": power or {},
            "faults": active_power_faults(power),
        }
        if err:
            result["error"] = err
        return result

    def set_power_rail(self, rail: str, on: bool) -> Dict[str, Any]:
        return self._power_request(build_power_rail_cmd(rail, on))

    def pi_power_off(self, delay_ms: Optional[int] = None) -> Dict[str, Any]:
        return self._power_request(build_power_pi_off_cmd(delay_ms))

    def power_cal(self, rail: Optional[str] = None) -> Dict[str, Any]:
        return self._power_request(build_power_cal_cmd(rail))

    def set_fan(self, duty: Optional[int] = None, auto: Optional[bool] = None) -> Dict[str, Any]:
        return self._power_request(build_fan_cmd(duty=duty, auto=auto))

    def i2c_scan(self) -> Dict[str, Any]:
        """I2C inventory: board chips, spare-socket sensors (VL53L0X/BME280/QMC5883L), unknown addresses."""
        return self._power_request(build_i2c_scan_cmd())
