from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile

from src.components.c1_spray_detection import service
from src.components.c1_spray_detection.schemas import FrameAnalysisResult, SafetyResult

router = APIRouter(tags=["C1 - Spray detection"])

ALLOWED_TYPES = {"image/jpeg", "image/png"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


@router.get("/health")
def health():
    return {"component": "c1_spray_detection", "status": "ok"}


def safety_detector_dependency():
    """Give the endpoint a loaded detector, or a clear 503 if the model is missing."""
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