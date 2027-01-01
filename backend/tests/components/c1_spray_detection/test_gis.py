import json
import uuid

import pytest
from fastapi.testclient import TestClient
from pyproj import Transformer

from src.components.c1_spray_detection.gis.models import GisFeature
from src.components.c1_spray_detection.gis.service import GisZones, apply_gis, parse_geojson, to_rows, utm_epsg
from src.common.missions.models import Estate
from src.database import get_db
from src.main import app

LON, LAT = 80.6588, 6.9497
EPSG = utm_epsg(LON, LAT)
TO_UTM = Transformer.from_crs(4326, EPSG, always_xy=True)
TO_LL = Transformer.from_crs(EPSG, 4326, always_xy=True)
E0, N0 = TO_UTM.transform(LON, LAT)


def ll(points):
    """Metres east/north of the origin -> [lon, lat] list."""
    lons, lats = TO_LL.transform([E0 + e for e, _ in points], [N0 + n for _, n in points])
    return [[x, y] for x, y in zip(lons, lats)]


def square(e, n, size=2.0):
    return ll([(e, n), (e + size, n), (e + size, n + size), (e, n + size), (e, n)])


def cell(e, n, decision="SPRAY"):
    return {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [square(e, n)]},
            "properties": {"cell_id": f"{e}_{n}", "decision": decision}}


GIS = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"layer": "field_boundary", "name": "Block A"},
     "geometry": {"type": "Polygon", "coordinates": [ll([(0, 0), (40, 0), (40, 40), (0, 40), (0, 0)])]}},
    {"type": "Feature", "properties": {"layer": "water", "name": "stream", "buffer_m": 5},
     "geometry": {"type": "LineString", "coordinates": ll([(-10, 20), (50, 20)])}},
]}


def zones():
    rows = to_rows(1, parse_geojson(GIS, None, "test"))
    return GisZones.build(rows, LON, LAT)


# ---------- parsing ----------

def test_parse_reads_layers_and_buffers():
    parsed = parse_geojson(GIS, None, "test")
    assert [p["layer"] for p in parsed] == ["field_boundary", "water"]
    assert parsed[1]["buffer_m"] == 5.0
    assert parsed[0]["buffer_m"] == 0.0          # default for field boundaries
def test_field_boundary_must_be_a_polygon():
    with pytest.raises(ValueError, match="must be a Polygon"):
        parse_geojson(GIS, "field_boundary", None)     # the stream line can't be a field

def test_parse_layer_argument_overrides():
    parsed = parse_geojson(GIS, "no_spray", None)
    assert {p["layer"] for p in parsed} == {"no_spray"}


@pytest.mark.parametrize("bad", [
    {"type": "Feature"},
    {"type": "FeatureCollection", "features": []},
    {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"layer": "lake"},
                                                "geometry": {"type": "Point", "coordinates": [0, 0]}}]},
])
def test_parse_rejects_bad_files(bad):
    with pytest.raises(ValueError):
        parse_geojson(bad, None, None)


# ---------- combining with the spray map ----------

def test_cell_inside_field_and_far_from_water_keeps_spray():
    cells, summary = apply_gis([cell(4, 4)], zones())
    assert cells[0]["properties"]["final_decision"] == "SPRAY"
    assert cells[0]["properties"]["gis_ok"] is True


def test_cell_outside_field_is_blocked():
    cells, _ = apply_gis([cell(60, 4)], zones())
    p = cells[0]["properties"]
    assert p["final_decision"] == "NO_SPRAY_GIS"
    assert p["gis_reason"] == "outside field boundary"


def test_cell_within_water_buffer_is_blocked():
    cells, _ = apply_gis([cell(10, 23)], zones())          # 3 m from the stream, buffer 5 m
    p = cells[0]["properties"]
    assert p["final_decision"] == "NO_SPRAY_GIS"
    assert "within 5 m of stream" in p["gis_reason"]


def test_cell_just_outside_water_buffer_sprays():
    cells, _ = apply_gis([cell(10, 26)], zones())          # 6 m from the stream
    assert cells[0]["properties"]["final_decision"] == "SPRAY"


def test_camera_no_spray_is_never_turned_into_spray():
    cells, _ = apply_gis([cell(4, 4, "NO_SPRAY"), cell(4, 8, "UNCERTAIN")], zones())
    assert [c["properties"]["final_decision"] for c in cells] == ["NO_SPRAY", "UNCERTAIN"]


def test_summary_counts_blocked_cells():
    _, summary = apply_gis([cell(4, 4), cell(60, 4), cell(10, 23), cell(4, 8, "NO_SPRAY")], zones())
    assert summary["camera_spray_cells"] == 3
    assert summary["blocked_by_gis_cells"] == 2
    assert summary["spray_cells"] == 1
    assert summary["blocked_by_gis_pct"] == pytest.approx(66.7)


# ---------- API (real database, rolled back) ----------

@pytest.fixture
def client(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_import_and_list_layers(client, db_session):
    estate = Estate(name=f"GIS test {uuid.uuid4().hex[:8]}")
    db_session.add(estate)
    db_session.flush()
    files = {"file": ("layers.geojson", json.dumps(GIS).encode(), "application/geo+json")}
    r = client.post(f"/api/c1/gis/estates/{estate.id}/layers", files=files,
                    data={"layer": "", "source": ""})       # what Swagger sends for empty fields
    assert r.status_code == 201, r.text
    assert r.json()["by_layer"] == {"field_boundary": 1, "water": 1}

    listed = client.get(f"/api/c1/gis/estates/{estate.id}/layers").json()["features"]
    assert {f["properties"]["layer"] for f in listed} == {"field_boundary", "water"}

    # replace=true swaps the water layer instead of adding a second copy
    client.post(f"/api/c1/gis/estates/{estate.id}/layers", files=files,
                data={"layer": "water", "replace": "true"})
    water = client.get(f"/api/c1/gis/estates/{estate.id}/layers", params={"layer": "water"}).json()
    assert len(water["features"]) == 2      # both features of the file, now as water
    assert db_session.query(GisFeature).filter_by(estate_id=estate.id).count() == 3


def test_import_errors(client, db_session):
    estate = Estate(name=f"GIS error {uuid.uuid4().hex[:8]}")
    db_session.add(estate)
    db_session.flush()
    bad = {"file": ("x.geojson", b"not json", "application/json")}
    assert client.post(f"/api/c1/gis/estates/{estate.id}/layers", files=bad).status_code == 422
    good = {"file": ("x.geojson", json.dumps(GIS).encode(), "application/json")}
    assert client.post("/api/c1/gis/estates/999999/layers", files=good).status_code == 404