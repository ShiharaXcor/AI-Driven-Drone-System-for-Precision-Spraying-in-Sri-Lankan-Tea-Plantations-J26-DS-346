import json
import uuid
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient
from geoalchemy2.shape import from_shape
from shapely.geometry import shape

from src.common.missions.models import Estate, Mission
from src.components.c1_spray_detection.gis.models import GisFeature
from src.components.c1_spray_detection.models import C1AnalysisRun, C1SafetyEvent, C1SprayCell
from src.database import get_db
from src.main import app
from tests.components.c1_spray_detection.test_gis import GIS, cell, ll

KML = "{http://www.opengis.net/kml/2.2}"


@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def make_run(db, with_gis=True):
    """A finished run with a 2 m grid over 0..48 m, a person, and (optionally) GIS layers:
    field 0..40 m, stream at n=20 (5 m buffer), building at (30, 30) (3 m buffer)."""
    estate = Estate(name=f"Export test {uuid.uuid4().hex[:8]}")
    mission = Mission(estate=estate, name="m")
    db.add_all([estate, mission])
    db.flush()
    run = C1AnalysisRun(mission_id=mission.id, status="done", settings={})
    db.add(run)
    db.flush()
    for e in range(0, 48, 2):
        for n in range(0, 48, 2):
            decision = "NO_SPRAY" if e == 0 else ("UNCERTAIN" if (e, n) == (10, 10) else "SPRAY")
            c = cell(e, n, decision)
            db.add(C1SprayCell(run_id=run.id, cell_id=c["properties"]["cell_id"], decision=decision,
                               dominant_class="tea", tea_fraction=1.0, observations=2,
                               geometry=c["geometry"]))
    lon, lat = ll([(5, 5)])[0]
    db.add(C1SafetyEvent(run_id=run.id, kind="person", label="person", confidence=0.9,
                         t=1.5, frame_index=3, lat=lat, lon=lon))
    if with_gis:
        for f in GIS["features"]:
            db.add(GisFeature(estate_id=estate.id, layer=f["properties"]["layer"],
                              name=f["properties"]["name"], buffer_m=f["properties"].get("buffer_m", 0),
                              geom=from_shape(shape(f["geometry"]), srid=4326)))
        db.add(GisFeature(estate_id=estate.id, layer="building", name="line room", buffer_m=3,
                          geom=from_shape(shape({"type": "Point", "coordinates": ll([(30, 30)])[0]}),
                                          srid=4326)))
    db.flush()
    return run


def test_spray_plan(client, db_session):
    run = make_run(db_session)
    r = client.get(f"/api/c1/runs/{run.id}/spray-plan", params={"tank_l": 2, "speed_ms": 0.5})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["settings"]["tank_l"] == 2 and plan["settings"]["is_placeholder"] is False
    assert 0 < plan["area"]["spray_m2"] < plan["area"]["surveyed_m2"]
    assert plan["liquid"]["tank_loads"] >= 1
    assert plan["flight"]["speed_ok"] is True
    assert len(plan["uncertain_cells"]) == 1
    assert plan["safety_events"][0]["kind"] == "person"
    assert not any("No GIS" in w for w in plan["warnings"])


def test_spray_plan_rejects_bad_settings(client, db_session):
    run = make_run(db_session)
    assert client.get(f"/api/c1/runs/{run.id}/spray-plan", params={"tank_l": 0}).status_code == 422


def test_spray_plan_without_gis_warns(client, db_session):
    run = make_run(db_session, with_gis=False)
    plan = client.get(f"/api/c1/runs/{run.id}/spray-plan").json()
    assert any("No GIS" in w for w in plan["warnings"])


def test_kml_export(client, db_session):
    run = make_run(db_session)
    r = client.get(f"/api/c1/runs/{run.id}/export/kml")
    assert r.status_code == 200
    assert "kml" in r.headers["content-type"]
    assert f"run_{run.id}.kml" in r.headers["content-disposition"]
    root = ET.fromstring(r.content)                         # valid XML
    folders = [f.find(f"{KML}name").text for f in root.iter(f"{KML}Folder")]
    assert any(f.startswith("Spray") for f in folders)
    assert any(f.startswith("Blocked by GIS") for f in folders)
    assert "GIS layers" in folders and "People / animals seen" in folders


def test_qgc_plan_export(client, db_session):
    run = make_run(db_session)
    r = client.get(f"/api/c1/runs/{run.id}/export/qgc-plan")
    assert r.status_code == 200
    plan = json.loads(r.content)
    assert plan["fileType"] == "Plan" and plan["mission"]["firmwareType"] == 12   # PX4
    fences = plan["geoFence"]["polygons"]
    assert len(fences) == 1 and fences[0]["inclusion"] is False                  # only the building
    lat, lon = fences[0]["polygon"][0]
    assert 6 < lat < 8 and 79 < lon < 82                                         # [lat, lon] order

    r = client.get(f"/api/c1/runs/{run.id}/export/qgc-plan",
                   params={"keep_out_layers": "building,water", "field_as_inclusion": True})
    fences = r.json()["geoFence"]["polygons"]
    assert [f["inclusion"] for f in fences].count(True) == 1
    assert [f["inclusion"] for f in fences].count(False) == 2