import uuid

import pytest
from fastapi.testclient import TestClient
from geoalchemy2.shape import from_shape
from shapely.geometry import shape

from src.common.missions.models import Estate, Mission
from src.components.c1_spray_detection.core.field_report import FoliarInput, field_report
from src.components.c1_spray_detection.gis.models import GisFeature
from src.components.c1_spray_detection.models import C1AnalysisRun, C1SprayCell
from src.database import get_db
from src.main import app
from tests.components.c1_spray_detection.test_gis import cell, ll


def field(name, e0, n0, e1, n1):
    return {"type": "Feature", "properties": {"name": name},
            "geometry": {"type": "Polygon",
                         "coordinates": [ll([(e0, n0), (e1, n0), (e1, n1), (e0, n1), (e0, n0)])]}}


def tea_cell(e, n, cls="tea"):
    c = cell(e, n)
    c["properties"]["dominant_class"] = cls
    return c


def grid(e0, e1, n0, n1, gap=lambda e, n: False):
    """2 m cells covering e0..e1, n0..n1 (metres); gap(e, n) -> soil cell."""
    return [tea_cell(e, n, "non_tea" if gap(e, n) else "tea")
            for e in range(e0, e1, 2) for n in range(n0, n1, 2)]


# Field A: 20 x 20 m = 400 m2, fully flown, a 4 x 4 m gap (16 m2 = 4 %)
FIELD_A = field("Block A", 0, 0, 20, 20)
CELLS_A = grid(0, 20, 0, 20, gap=lambda e, n: 8 <= e < 12 and 8 <= n < 12)


def test_fully_flown_field():
    r = field_report(CELLS_A, [FIELD_A], FoliarInput(kg_per_ha=1.5, water_l_per_ha=400))
    a = r["fields"][0]
    assert a["field"] == "Block A"
    assert a["registered_ha"] == pytest.approx(0.04, rel=0.01)
    assert a["coverage_pct"] == pytest.approx(100, abs=1)
    assert a["tea_pct"] == pytest.approx(96, abs=0.5)
    assert a["tea_ha_estimated"] == pytest.approx(0.0384, rel=0.01)
    assert a["foliar"]["product_kg"] == pytest.approx(0.0384 * 1.5, rel=0.02)
    assert a["foliar"]["water_l"] == pytest.approx(0.0384 * 400, rel=0.02)
    assert a["foliar"]["saved_kg"] == pytest.approx(0.0016 * 1.5, abs=0.01)
    assert len(a["gap_patches"]) == 1 and a["gap_patches"][0]["area_m2"] == pytest.approx(16, rel=0.02)
    assert a["warnings"] == []
    assert "SSFR" in r["main_fertilizer_note"] or "Site-Specific" in r["main_fertilizer_note"]


def test_partly_flown_field_gives_no_amount():
    half = grid(0, 20, 0, 10)                                   # only 50 % flown
    a = field_report(half, [FIELD_A], FoliarInput())["fields"][0]
    assert a["coverage_pct"] == pytest.approx(50, abs=1)
    assert a["tea_ha_estimated"] is None and a["foliar"]["product_kg"] is None
    assert "fly again" in a["warnings"][0]


def test_cells_go_to_the_right_field_and_outside_is_counted():
    field_b = field("Block B", 30, 0, 40, 20)
    cells = CELLS_A + grid(30, 40, 0, 20) + grid(60, 64, 0, 4)  # last 4 cells outside both
    r = field_report(cells, [FIELD_A, field_b], FoliarInput())
    assert [f["field"] for f in r["fields"]] == ["Block A", "Block B"]
    assert r["fields"][1]["tea_pct"] == 100
    assert r["totals"]["fields"] == 2
    assert any("4 cells are outside" in w for w in r["warnings"])


def test_small_gaps_are_ignored_and_unflown_field_warned():
    cells = grid(0, 20, 0, 20, gap=lambda e, n: (e, n) == (0, 0))   # one 4 m2 gap < 8 m2
    far = field("Block C", 100, 100, 120, 120)
    r = field_report(cells, [FIELD_A, far], FoliarInput())
    assert r["fields"][0]["gap_patches"] == []
    assert r["fields"][1]["warnings"] == ["Field not flown"]


def test_no_fields():
    r = field_report(CELLS_A, [], FoliarInput())
    assert r["fields"] == [] and "No field boundaries" in r["warnings"][0]


# ---------- API ----------

@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_field_report_api(client, db_session):
    estate = Estate(name=f"Field report {uuid.uuid4().hex[:8]}")
    mission = Mission(estate=estate, name="m")
    db_session.add_all([estate, mission])
    db_session.flush()
    run = C1AnalysisRun(mission_id=mission.id, status="done",
                        settings={"landcover": {"backend": "exg"}})
    db_session.add(run)
    db_session.flush()
    for c in CELLS_A:
        db_session.add(C1SprayCell(run_id=run.id, cell_id=c["properties"]["cell_id"], decision="SPRAY",
                                   dominant_class=c["properties"]["dominant_class"], tea_fraction=1.0,
                                   observations=3, geometry=c["geometry"]))
    db_session.add(GisFeature(estate_id=estate.id, layer="field_boundary", name="Block A", buffer_m=0,
                              geom=from_shape(shape(FIELD_A["geometry"]), srid=4326)))
    db_session.flush()

    r = client.get(f"/api/c1/runs/{run.id}/field-report", params={"kg_per_ha": 2.75})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["inputs"]["kg_per_ha"] == 2.75
    assert body["fields"][0]["tea_pct"] == pytest.approx(96, abs=0.5)
    assert any("PLACEHOLDER" in w for w in body["warnings"])
    assert client.get(f"/api/c1/runs/{run.id}/field-report",
                      params={"kg_per_ha": 0}).status_code == 422