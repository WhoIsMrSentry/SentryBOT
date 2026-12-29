from modules.autonomy.services.living_needs import LivingNeedsEngine

def test_homeostasis_battery_low():
    engine = LivingNeedsEngine()
    out_normal = engine.tick(state={"battery_percent": 100.0, "last_interaction": 0.0})
    out_low = engine.tick(state={"battery_percent": 15.0, "last_interaction": 0.0})
    
    assert out_low["scores"]["energy"] < out_normal["scores"]["energy"]
    assert out_low["scores"]["rest"] > out_normal["scores"]["rest"]

def test_homeostasis_thermal_fatigue():
    engine = LivingNeedsEngine()
    out_cool = engine.tick(state={"cpu_temp_c": 45.0, "last_interaction": 0.0})
    out_hot = engine.tick(state={"cpu_temp_c": 82.0, "last_interaction": 0.0})
    
    assert out_hot["scores"]["energy"] < out_cool["scores"]["energy"]
    assert out_hot["scores"]["rest"] > out_cool["scores"]["rest"]


def test_what_is_not_known_does_not_make_it_tired():
    engine, calm = LivingNeedsEngine(), {"last_interaction": 0.0}
    known = engine.tick(state={**calm, "battery_percent": 80, "cpu_temp_c": 45.0})["scores"]
    unknown = engine.tick(state={**calm, "battery_percent": None, "cpu_temp_c": None})["scores"]
    assert (unknown["energy"], unknown["rest"]) == (known["energy"], known["rest"])
    assert engine.tick(state={**calm, "battery_percent": 0})["scores"]["rest"] == 1.0  # empty is not "unknown"
