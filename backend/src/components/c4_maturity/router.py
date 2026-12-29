from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from src.components.c4_maturity import service
from src.components.c4_maturity.schemas import CellPrescription

router = APIRouter(tags=["C4 - Maturity"])

ALLOWED_TYPES = {"image/jpeg", "image/png"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


@router.get("/health")
def health():
    return {"component": "c4_maturity", "status": "ok"}


def classifier_dependency():
    """Give the endpoint a loaded classifier, or a clear 503 if the model is missing."""
    try:
        return service.get_classifier()
    except service.ModelNotAvailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/prescribe/cell", response_model=CellPrescription)
def prescribe_cell(
    file: Annotated[UploadFile, File(description="Frame image (JPG or PNG)")],
    mission_id: Annotated[str, Form()],
    cell_id: Annotated[str, Form()],
    frame_id: Annotated[str, Form()],
    c1_decision: Annotated[Literal["SPRAY", "NO_SPRAY", "UNCERTAIN"], Form()],
    classifier: Annotated[object, Depends(classifier_dependency)],
):
    """Maturity + spray level for one cell that C1 analysed."""
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Only JPG and PNG images are accepted")
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Image is larger than 20 MB")
    try:
        image = service.decode_image(data)
    except service.InvalidImageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return service.prescribe_cell(image, classifier, mission_id=mission_id, cell_id=cell_id,
                                  frame_id=frame_id, c1_decision=c1_decision)