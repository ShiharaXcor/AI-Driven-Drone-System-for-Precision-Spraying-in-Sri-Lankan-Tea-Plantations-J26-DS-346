import pytest

from src.components.c1_spray_detection.core.plan import SprayerSettings, area_m2, make_plan
from tests.components.c1_spray_detection.test_gis import cell


def final(c, decision):
    """Turn a test cell into an operator-map cell with a final decision."""
    return {**c, "properties": {**c["properties"], "final_decision": decision}}


def test_cell_area_is_about_4_m2():
    assert area_m2(cell(0, 0)["geometry"]) == pytest.approx(4.0, rel=0.01)


def test_plan_numbers():
    # 25 SPRAY cells of 2x2 m = 100 m2 = 0.01 ha; 75 blocked
    cells = [final(cell(2 * i, 0), "SPRAY") for i in range(25)]
    cells += [final(cell(2 * i, 10), "NO_SPRAY_GIS") for i in range(75)]
    s = SprayerSettings(tank_l=0.5, swath_m=2, pump_lpm=1, rate_l_per_ha=100,
                        speed_ms=1, reserve_pct=10)
    plan = make_plan(cells, [], s, gis_applied=True)
    assert plan["area"]["spray_m2"] == pytest.approx(100, rel=0.01)
    assert plan["area"]["spray_pct_of_surveyed"] == pytest.approx(25, abs=0.1)
    assert plan["liquid"]["needed_l"] == pytest.approx(1.0, rel=0.01)          # 0.01 ha * 100 L/ha
    assert plan["liquid"]["with_reserve_l"] == pytest.approx(1.1, rel=0.01)
    assert plan["liquid"]["tank_loads"] == 3                                     # 1.1 / 0.5 -> 3
    assert plan["liquid"]["refills"] == 2
    assert plan["liquid"]["saved_vs_blanket_l"] == pytest.approx(3.0, rel=0.01)
    assert plan["flight"]["flow_needed_lpm"] == pytest.approx(1.2)              # 0.01 L/m2 * 2 m * 1 m/s * 60
    assert plan["flight"]["max_speed_ms"] == pytest.approx(0.83, abs=0.01)
    assert plan["flight"]["speed_ok"] is False
    assert any("too fast" in w for w in plan["warnings"])


def test_placeholder_and_missing_gis_are_warned():
    plan = make_plan([final(cell(0, 0), "SPRAY")], [], SprayerSettings(), gis_applied=False)
    assert plan["settings"]["is_placeholder"] is True
    assert any("PLACEHOLDER" in w for w in plan["warnings"])
    assert any("No GIS" in w for w in plan["warnings"])


def test_uncertain_cells_and_events_are_listed():
    cells = [final(cell(0, 0), "UNCERTAIN"), final(cell(2, 0), "SPRAY")]
    events = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [80.65, 6.95]},
               "properties": {"kind": "person", "label": "person", "t": 3.0}}]
    plan = make_plan(cells, events, SprayerSettings(speed_ms=0.5), gis_applied=True)
    assert len(plan["uncertain_cells"]) == 1 and "lon" in plan["uncertain_cells"][0]
    assert plan["safety_events"][0]["kind"] == "person"
    assert plan["flight"]["speed_ok"] is True
    assert sum("UNCERTAIN" in w or "people" in w for w in plan["warnings"]) == 2


def test_nothing_to_spray():
    plan = make_plan([final(cell(0, 0), "NO_SPRAY")], [], SprayerSettings(), gis_applied=True)
    assert plan["liquid"]["tank_loads"] == 0
    assert plan["flight"]["spray_time_min"] == 0