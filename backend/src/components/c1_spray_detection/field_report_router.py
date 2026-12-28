"""S7-F Estate Manager Field Report endpoint (kept in its own file so it is
easy to remove if the supervisor decides it is out of scope)."""
from fastapi import APIRouter, Depends
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, Field
from shapely.geometry import mapping
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.common.missions.models import Mission
from src.components.c1_spray_detection.core.field_report import FoliarInput, field_report
from src.components.c1_spray_detection.gis.models import GisFeature
from src.database import get_db

router = APIRouter(tags=["C1 - Estate manager report"])


class FieldReportIn(BaseModel):
    """Manager inputs. Defaults = TRI example for zinc sulphate on mature tea
    (1.5 kg in 400 L water per ha per application, fields < 2000 kg made tea/ha/yr)."""
    product: str = Field("Zinc sulphate", max_length=60)
    kg_per_ha: float = Field(1.5, gt=0, le=100, description="Product per ha per application (kg)")
    water_l_per_ha: float = Field(400.0, gt=0, le=2000, description="Spray water per ha (L)")
    min_coverage_pct: float = Field(80.0, ge=0, le=100,
                                    description="Field must be flown at least this much")


@router.get("/runs/{run_id}/field-report")
def get_field_report(run_id: int, inputs: FieldReportIn = Depends(), db: Session = Depends(get_db)):
    """Measured tea area, gaps and foliar fertilizer needed per field (decision support)."""
    from src.components.c1_spray_detection.router import _get_run, get_run_map  # avoid circular import

    camera_map = get_run_map(run_id, db)
    run = _get_run(db, run_id)
    mission = db.get(Mission, run.mission_id)
    rows = db.scalars(select(GisFeature).where(GisFeature.estate_id == mission.estate_id,
                                               GisFeature.layer == "field_boundary")).all()
    fields = [{"type": "Feature", "geometry": mapping(to_shape(r.geom)), "properties": {"name": r.name}}
              for r in rows]
    report = field_report(camera_map["features"], fields, FoliarInput(**inputs.model_dump()))
    if (run.settings or {}).get("landcover", {}).get("backend") == "exg":
        report["warnings"].append("Tea area comes from the PLACEHOLDER colour model (ExG), "
                                  "not the trained segmentation model yet")
    return report