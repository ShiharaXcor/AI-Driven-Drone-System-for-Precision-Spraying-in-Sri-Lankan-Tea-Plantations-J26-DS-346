from src.components.c4_maturity.core.rules import decide


def test_each_maturity_maps_to_its_level():
    assert decide("young", 0.9)["spray_level"] == "low"
    assert decide("medium", 0.9)["spray_level"] == "normal"
    assert decide("mature", 0.9)["spray_level"] == "high"


def test_confident_result_is_not_flagged():
    r = decide("young", 0.9)
    assert r["needs_review"] is False and r["reason"] == "maturity_rule"


def test_low_confidence_falls_back_to_normal_and_flags():
    r = decide("mature", 0.4)
    assert r["spray_level"] == "normal"
    assert r["needs_review"] is True and r["reason"] == "low_confidence"


def test_threshold_value_itself_is_trusted():
    assert decide("young", 0.60)["needs_review"] is False


def test_unknown_class_is_flagged():
    r = decide("weed", 0.99)
    assert r["spray_level"] == "normal" and r["reason"] == "unknown_class"


def test_output_carries_rule_version_and_rate():
    r = decide("mature", 0.95)
    assert r["rule_version"] == "v1" and r["rate_multiplier"] == 1.3