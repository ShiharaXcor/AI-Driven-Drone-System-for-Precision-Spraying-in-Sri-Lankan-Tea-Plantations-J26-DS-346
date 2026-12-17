"""Shared GIS API: import and list an estate's GIS layers."""
import json
from typing import Literal
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from geoalchemy2.shape import to_shape
from shapely.geometry import mapping
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.components.c1_spray_detection.gis.models import GIS_LAYERS, GisFeature
from src.components.c1_spray_detection.gis.service import parse_geojson, to_rows
from src.common.missions.models import Estate
from src.database import get_db

router = APIRouter(tags=["GIS layers"])
MAX_GIS_BYTES = 10 * 1024 * 1024


def _estate(db: Session, estate_id: int) -> Estate:
    estate = db.get(Estate, estate_id)
    if estate is None:
        raise HTTPException(status_code=404, detail=f"Estate {estate_id} not found")
    return estate


@router.post("/estates/{estate_id}/layers", status_code=201)
def import_layer(
    estate_id: int,
    file: UploadFile = File(..., description="GeoJSON FeatureCollection (.geojson/.json)"),
    layer: Literal["", "field_boundary", "water", "building", "road", "no_spray", "other"] | None = Form(
        None, description="Leave empty (or --) to use each feature's properties.layer"),
    replace: bool = Form(False, description="Delete this estate's existing features of the same layer(s) first"),
    source: str | None = Form(None, description='Where the data came from, e.g. "QGIS", "OSM". Leave empty to keep the file\'s value'),
    db: Session = Depends(get_db),
):
    """Import GIS features (field boundaries, water, buildings, roads, no-spray zones)."""
    layer, source = layer or None, source or None    # Swagger sends "" for empty fields
    _estate(db, estate_id)
    raw = file.file.read(MAX_GIS_BYTES + 1)
    if len(raw) > MAX_GIS_BYTES:
        raise HTTPException(status_code=413, detail="GIS file larger than 10 MB")
    try:
        parsed = parse_geojson(json.loads(raw), layer, source)
    except (ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if replace:
        layers = {p["layer"] for p in parsed}
        db.execute(delete(GisFeature).where(GisFeature.estate_id == estate_id,
                                            GisFeature.layer.in_(layers)))
    rows = to_rows(estate_id, parsed)
    db.add_all(rows)
    db.commit()
    counts = {}
    for p in parsed:
        counts[p["layer"]] = counts.get(p["layer"], 0) + 1
    return {"estate_id": estate_id, "imported": len(rows), "by_layer": counts}


@router.get("/estates/{estate_id}/layers")
def list_layers(estate_id: int, layer: str | None = None, db: Session = Depends(get_db)):
    """All GIS features of an estate as GeoJSON (optionally one layer)."""
    _estate(db, estate_id)
    query = select(GisFeature).where(GisFeature.estate_id == estate_id)
    if layer:
        query = query.where(GisFeature.layer == layer)
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": mapping(to_shape(f.geom)),
         "properties": {"id": f.id, "layer": f.layer, "name": f.name,
                        "buffer_m": f.buffer_m, "source": f.source}}
        for f in db.scalars(query).all()]}


@router.delete("/features/{feature_id}", status_code=204)
def delete_feature(feature_id: int, db: Session = Depends(get_db)):
    feature = db.get(GisFeature, feature_id)
    if feature is None:
        raise HTTPException(status_code=404, detail=f"GIS feature {feature_id} not found")
    db.delete(feature)
    db.commit()