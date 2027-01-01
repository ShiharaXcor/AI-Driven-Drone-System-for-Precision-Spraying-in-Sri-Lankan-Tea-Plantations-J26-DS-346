"""Background job: analyse one run of a flight and save the results.

Runs after the API has already answered, so uploading a video returns at once
and the dashboard polls the run's status/progress.
"""
from datetime import datetime, timezone

from sqlalchemy import delete, select

from src.common.missions.models import FlightAsset
from src.components.c1_spray_detection.core.mapping import NoSafety, analyse_flight
from src.components.c1_spray_detection.models import (
    C1AnalysisRun,
    C1Frame,
    C1SafetyEvent,
    C1SprayCell,
)


def _latest_asset(db, mission_id: int, kind: str) -> FlightAsset:
    asset = db.scalars(select(FlightAsset)
                       .where(FlightAsset.mission_id == mission_id, FlightAsset.kind == kind)
                       .order_by(FlightAsset.id.desc())).first()
    if asset is None:
        raise ValueError(f"Mission {mission_id} has no {kind} file")
    return asset


def run_analysis(run_id: int, session_factory, storage, safety_factory) -> None:
    """Analyse a run. Never raises: errors are stored on the run as status='failed'."""
    db = session_factory()
    try:
        run = db.get(C1AnalysisRun, run_id)
        run.status, run.progress, run.error = "running", 0.0, None
        run.started_at = datetime.now(timezone.utc)
        db.commit()

        video = storage.path(_latest_asset(db, run.mission_id, "video").storage_key)
        srt = storage.path(_latest_asset(db, run.mission_id, "srt").storage_key)
        settings = run.settings
        safety = (safety_factory() if settings["safety"]["enabled"]
                  else NoSafety(settings["safety"]["thresholds"]))

        def progress(fraction: float) -> None:
            run.progress = round(fraction, 3)
            db.commit()

        result = analyse_flight(video, srt, settings, safety, progress)

        # Replace any partial results, then store the new ones
        for model in (C1Frame, C1SprayCell, C1SafetyEvent):
            db.execute(delete(model).where(model.run_id == run_id))
        db.add_all(C1Frame(run_id=run_id, **f) for f in result.frames)
        for feature in result.grid.to_geojson()["features"]:
            p = feature["properties"]
            db.add(C1SprayCell(run_id=run_id, cell_id=p["cell_id"], decision=p["decision"],
                               dominant_class=p["dominant_class"], tea_fraction=p["tea_fraction"],
                               observations=p["observations"], geometry=feature["geometry"]))
        db.add_all(C1SafetyEvent(run_id=run_id, kind=e.kind, label=e.label,
                                 confidence=e.confidence, t=round(e.t, 3),
                                 frame_index=e.frame, lat=e.lat, lon=e.lon)
                   for e in result.grid.events)

        run.status, run.progress, run.summary = "done", 1.0, result.summary
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - any failure must be recorded on the run
        db.rollback()
        run = db.get(C1AnalysisRun, run_id)
        if run is not None:
            run.status, run.error = "failed", f"{type(exc).__name__}: {exc}"
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()