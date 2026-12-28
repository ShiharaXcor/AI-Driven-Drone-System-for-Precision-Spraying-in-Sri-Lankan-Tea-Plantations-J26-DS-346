from pathlib import Path

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import JSONResponse, Response
from geoalchemy2.shape import to_shape
from shapely.geometry import mapping
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.components.c1_spray_detection.gis.models import GisFeature
from src.components.c1_spray_detection.gis.service import GisZones, apply_gis
from src.common.missions.models import Estate, FlightAsset, Mission
from src.components.c1_spray_detection import jobs, service
from src.components.c1_spray_detection.core.mapping import build_settings
from src.components.c1_spray_detection.core.plan import SprayerSettings, make_plan
from src.components.c1_spray_detection.exports import to_kml, to_qgc_plan
from src.components.c1_spray_detection.models import (
    C1AnalysisRun,
    C1SafetyEvent,
    C1SprayCell,
)
from src.components.c1_spray_detection.schemas import (
    FlightUploadOut,
    FrameAnalysisResult,
    RunOut,
    RunSettingsIn,
    SafetyResult,
    SprayerSettingsIn,
)
from src.database import SessionLocal, get_db
from src.storage import get_storage

router = APIRouter(tags=["C1 - Spray detection"])

ALLOWED_TYPES = {"image/jpeg", "image/png"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


@router.get("/health")
def health():
    return {"component": "c1_spray_detection", "status": "ok"}


def safety_detector_dependency():
    try:
        return service.get_safety_detector()
    except service.ModelNotAvailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def landcover_dependency():
    return service.get_landcover()


def read_image_upload(file: UploadFile) -> bytes:
    """Shared upload checks for every image endpoint."""
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Only JPG and PNG images are accepted")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image is larger than 20 MB")
    return data


@router.post("/detect/safety", response_model=SafetyResult)
def detect_safety(
    file: UploadFile = File(..., description="Drone image (JPG or PNG)"),
    detector=Depends(safety_detector_dependency),
):
    """Detect people and animals in one image. hazard=True means spraying must stop."""
    data = read_image_upload(file)
    try:
        return service.analyse_safety(data, file.filename or "upload", detector)
    except service.InvalidImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/analyze/frame", response_model=FrameAnalysisResult)
def analyze_frame(
    file: UploadFile = File(..., description="Drone image (JPG or PNG)"),
    geofence_ok: bool = Query(True, description="False = drone is outside the allowed area"),
    detector=Depends(safety_detector_dependency),
    landcover=Depends(landcover_dependency),
):
    """Full C1 analysis of one frame: SPRAY / NO_SPRAY / UNCERTAIN with the reason."""
    data = read_image_upload(file)
    try:
        return service.analyse_frame(data, file.filename or "upload", detector,
                                     landcover, geofence_ok)
    except service.InvalidImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# =====================================================================
# S7: flights (raw data, saved once) and analysis runs (repeatable)
# =====================================================================
VIDEO_TYPES = {".mp4", ".mov", ".avi", ".mkv"}


def session_factory_dependency():
    """How background jobs open their own database session (replaced in tests)."""
    return SessionLocal


def safety_factory_dependency():
    """How background jobs get the people/animal model (replaced in tests)."""
    return service.get_safety_detector


def _create_run(db: Session, mission_id: int, overrides: dict, note: str | None) -> C1AnalysisRun:
    try:
        settings = build_settings(overrides)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    run = C1AnalysisRun(mission_id=mission_id, status="queued", progress=0.0,
                        settings=settings, note=note, is_official=False)
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def _get_run(db: Session, run_id: int) -> C1AnalysisRun:
    run = db.get(C1AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    return run


@router.post("/flights", response_model=FlightUploadOut, status_code=201)
def upload_flight(
    background: BackgroundTasks,
    estate: str = Form(..., min_length=1, max_length=120, description="Estate name"),
    mission_name: str = Form(..., min_length=1, max_length=160),
    drone: str = Form("DJI Mini 3"),
    video: UploadFile = File(..., description="Drone video (.mp4/.mov)"),
    srt: UploadFile = File(..., description="DJI subtitle file with GPS (.SRT)"),
    db: Session = Depends(get_db),
    storage=Depends(get_storage),
    session_factory=Depends(session_factory_dependency),
    safety_factory=Depends(safety_factory_dependency),
):
    """Save a flight's raw files once and start the first analysis run."""
    if Path(video.filename or "").suffix.lower() not in VIDEO_TYPES:
        raise HTTPException(status_code=415, detail="Video must be .mp4, .mov, .avi or .mkv")
    if Path(srt.filename or "").suffix.lower() != ".srt":
        raise HTTPException(status_code=415, detail="GPS file must be a DJI .SRT file")

    estate_row = db.scalars(select(Estate).where(Estate.name == estate)).first()
    if estate_row is None:
        estate_row = Estate(name=estate)
        db.add(estate_row)
        db.flush()
    mission = Mission(estate_id=estate_row.id, name=mission_name, drone=drone)
    db.add(mission)
    db.flush()

    for kind, upload in (("video", video), ("srt", srt)):
        suffix = Path(upload.filename).suffix.lower()
        key = f"missions/{mission.id}/raw/{kind}{suffix}"
        size, sha = storage.save_stream(key, upload.file)
        db.add(FlightAsset(mission_id=mission.id, kind=kind, storage_key=key,
                           original_name=upload.filename, size_bytes=size, sha256=sha))
    db.commit()

    run = _create_run(db, mission.id, {}, note="first analysis")
    background.add_task(jobs.run_analysis, run.id, session_factory, storage, safety_factory)
    return FlightUploadOut(estate_id=estate_row.id, mission_id=mission.id,
                           run=RunOut.model_validate(run))


@router.post("/missions/{mission_id}/runs", response_model=RunOut, status_code=201)
def analyse_again(
    mission_id: int,
    background: BackgroundTasks,
    overrides: RunSettingsIn = Body(default_factory=RunSettingsIn),
    db: Session = Depends(get_db),
    storage=Depends(get_storage),
    session_factory=Depends(session_factory_dependency),
    safety_factory=Depends(safety_factory_dependency),
):
    """Analyse an existing flight again (new settings / model), without flying again."""
    if db.get(Mission, mission_id) is None:
        raise HTTPException(status_code=404, detail=f"Mission {mission_id} not found")
    values = overrides.model_dump(exclude_none=True)
    note = values.pop("note", None)
    run = _create_run(db, mission_id, values, note)
    background.add_task(jobs.run_analysis, run.id, session_factory, storage, safety_factory)
    return run


@router.get("/missions/{mission_id}/runs", response_model=list[RunOut])
def list_runs(mission_id: int, db: Session = Depends(get_db)):
    return db.scalars(select(C1AnalysisRun).where(C1AnalysisRun.mission_id == mission_id)
                      .order_by(C1AnalysisRun.id)).all()


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, db: Session = Depends(get_db)):
    """Status and progress of a run (the dashboard polls this)."""
    return _get_run(db, run_id)


@router.get("/runs/{run_id}/map")
def get_run_map(run_id: int, db: Session = Depends(get_db)):
    """The spray map of a run as GeoJSON (contract section 3)."""
    run = _get_run(db, run_id)
    if run.status != "done":
        raise HTTPException(status_code=409, detail=f"Run is {run.status}, map not ready")
    cells = db.scalars(select(C1SprayCell).where(C1SprayCell.run_id == run_id)).all()
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": c.geometry,
         "properties": {"cell_id": c.cell_id, "decision": c.decision,
                        "dominant_class": c.dominant_class, "tea_fraction": c.tea_fraction,
                        "observations": c.observations}}
        for c in cells]}


@router.get("/runs/{run_id}/events")
def get_run_events(run_id: int, db: Session = Depends(get_db)):
    """People / animals seen in a run, as GeoJSON points (contract section 2)."""
    _get_run(db, run_id)
    events = db.scalars(select(C1SafetyEvent).where(C1SafetyEvent.run_id == run_id)).all()
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "Point", "coordinates": [e.lon, e.lat]},
         "properties": {"kind": e.kind, "label": e.label, "confidence": e.confidence,
                        "t": e.t, "frame": e.frame_index}}
        for e in events]}


@router.post("/runs/{run_id}/official", response_model=RunOut)
def make_official(run_id: int, db: Session = Depends(get_db)):
    """Mark the accepted run of a mission (C4 and the dashboard use this one)."""
    run = _get_run(db, run_id)
    if run.status != "done":
        raise HTTPException(status_code=409, detail="Only a finished run can be official")
    for other in db.scalars(select(C1AnalysisRun).where(C1AnalysisRun.mission_id == run.mission_id)):
        other.is_official = other.id == run.id
    db.commit()
    db.refresh(run)
    return run


# =====================================================================
# S7-D / S7-E: operator map (camera + GIS), spray plan and exports
# =====================================================================
def _operator_data(run_id: int, db: Session):
    """Camera map + GIS -> (cells with final_decision, summary, zones or None, GIS rows).
    A helper, NOT an endpoint: it has no @router decorator."""
    camera_map = get_run_map(run_id, db)
    run = _get_run(db, run_id)
    mission = db.get(Mission, run.mission_id)
    gis_rows = db.scalars(select(GisFeature).where(GisFeature.estate_id == mission.estate_id)).all()
    cells = camera_map["features"]
    if not cells or not gis_rows:
        cells = [{**c, "properties": {**c["properties"], "camera_decision": c["properties"]["decision"],
                                      "gis_ok": None, "gis_reason": None,
                                      "final_decision": c["properties"]["decision"]}}
                 for c in cells]
        return cells, {}, None, gis_rows
    lon, lat = cells[0]["geometry"]["coordinates"][0][0]
    zones = GisZones.build(gis_rows, lon, lat)
    cells, summary = apply_gis(cells, zones)
    return cells, summary, zones, gis_rows


@router.get("/runs/{run_id}/operator-map")
def get_operator_map(run_id: int, db: Session = Depends(get_db)):
    """The camera spray map combined with the estate's GIS layers.
    Each cell gets final_decision (SPRAY / NO_SPRAY / UNCERTAIN / NO_SPRAY_GIS)
    and gis_reason, e.g. "water: within 10 m of stream"."""
    cells, summary, zones, gis_rows = _operator_data(run_id, db)
    result = {"type": "FeatureCollection", "features": cells, "summary": summary,
              "gis_layers_used": len(gis_rows) if zones else 0}
    if cells and zones is None:
        result["note"] = "No GIS layers imported for this estate"
    return result


@router.get("/runs/{run_id}/spray-plan")
def get_spray_plan(run_id: int, settings: SprayerSettingsIn = Depends(), db: Session = Depends(get_db)):
    """What the operator needs before the spray flight: area, litres, tank loads,
    safe speed, time, UNCERTAIN cells to check and people/animals seen."""
    cells, _, zones, _ = _operator_data(run_id, db)
    events = get_run_events(run_id, db)["features"]
    return make_plan(cells, events, SprayerSettings(**settings.model_dump()), gis_applied=zones is not None)


@router.get("/runs/{run_id}/export/kml")
def export_kml(run_id: int, db: Session = Depends(get_db)):
    """Download the operator map as KML (Google Earth / Google My Maps)."""
    cells, _, _, gis_rows = _operator_data(run_id, db)
    events = get_run_events(run_id, db)["features"]
    gis = [{"type": "Feature", "geometry": mapping(to_shape(g.geom)),
            "properties": {"layer": g.layer, "name": g.name, "buffer_m": g.buffer_m}} for g in gis_rows]
    kml = to_kml(f"TeaDrone run {run_id}", cells, events, gis)
    return Response(kml, media_type="application/vnd.google-earth.kml+xml",
                    headers={"Content-Disposition": f'attachment; filename="run_{run_id}.kml"'})


@router.get("/runs/{run_id}/export/qgc-plan")
def export_qgc_plan(
    run_id: int,
    keep_out_layers: str = Query("building,no_spray",
                                 description="Comma-separated GIS layers the drone must NOT fly over"),
    field_as_inclusion: bool = Query(False, description="Also add the field as a stay-inside fence "
                                                        "(only if you take off inside the field)"),
    speed_ms: float = Query(1.0, gt=0, le=10),
    db: Session = Depends(get_db),
):
    """Download a QGroundControl .plan with geofence keep-out zones from the GIS layers."""
    cells, _, zones, gis_rows = _operator_data(run_id, db)
    if not cells:
        raise HTTPException(status_code=409, detail="Run has no cells")
    lon, lat = cells[0]["geometry"]["coordinates"][0][0]
    layers = tuple(x.strip() for x in keep_out_layers.split(",") if x.strip())
    plan = to_qgc_plan(zones, gis_rows, lon, lat, layers, field_as_inclusion, speed_ms)
    return JSONResponse(plan, headers={"Content-Disposition": f'attachment; filename="run_{run_id}_geofence.plan"'})


# GIS layer API lives under C1: /api/c1/gis/...
from src.components.c1_spray_detection.gis.router import router as gis_router  # noqa: E402
router.include_router(gis_router, prefix="/gis")



# S7-F Estate manager field report: /api/c1/runs/{id}/field-report (remove these 2 lines to drop it)
from src.components.c1_spray_detection.field_report_router import router as field_report_router  # noqa: E402
router.include_router(field_report_router)