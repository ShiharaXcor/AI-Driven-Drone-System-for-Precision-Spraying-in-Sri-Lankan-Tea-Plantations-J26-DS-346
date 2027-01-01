"""Component 1 tables. Every analysis of a flight is a separate RUN, so a flight
can be analysed again (new settings / new model) without flying again.

missions (shared) -> c1_analysis_runs -> c1_frames
                                      -> c1_spray_cells
                                      -> c1_safety_events

Portable on purpose: positions are plain lat/lon numbers and cell shapes are
GeoJSON, so these tables work on any SQL database the team chooses later.
"""
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

RUN_STATUSES = ("queued", "running", "done", "failed")


class C1AnalysisRun(Base):
    __tablename__ = "c1_analysis_runs"
    __table_args__ = (
        CheckConstraint(f"status IN {RUN_STATUSES}", name="ck_c1_runs_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    mission_id: Mapped[int] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    progress: Mapped[float] = mapped_column(Float, default=0.0)      # 0.0 - 1.0
    settings: Mapped[dict] = mapped_column(JSON)                      # exact settings used
    summary: Mapped[dict | None] = mapped_column(JSON)                # counts, area, timing
    error: Mapped[str | None] = mapped_column(Text)
    is_official: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    frames: Mapped[list["C1Frame"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    cells: Mapped[list["C1SprayCell"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    events: Mapped[list["C1SafetyEvent"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class C1Frame(Base):
    """One analysed video frame: where the drone was and what C1 decided."""
    __tablename__ = "c1_frames"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("c1_analysis_runs.id", ondelete="CASCADE"), index=True)
    frame_index: Mapped[int] = mapped_column(Integer)
    t: Mapped[float] = mapped_column(Float)                 # seconds from video start
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    rel_alt: Mapped[float | None] = mapped_column(Float)
    heading: Mapped[float] = mapped_column(Float)
    decision: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str] = mapped_column(String(40))
    tea_fraction: Mapped[float] = mapped_column(Float)
    shadow_ratio: Mapped[float] = mapped_column(Float)
    image_key: Mapped[str | None] = mapped_column(String(500))   # saved image for C4 (optional)


class C1SprayCell(Base):
    """One 2 m x 2 m map cell of a run."""
    __tablename__ = "c1_spray_cells"
    __table_args__ = (UniqueConstraint("run_id", "cell_id", name="uq_c1_cells_run_cell"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("c1_analysis_runs.id", ondelete="CASCADE"), index=True)
    cell_id: Mapped[str] = mapped_column(String(40))
    decision: Mapped[str] = mapped_column(String(12))
    dominant_class: Mapped[str] = mapped_column(String(30))
    tea_fraction: Mapped[float] = mapped_column(Float)
    observations: Mapped[int] = mapped_column(Integer)
    geometry: Mapped[dict] = mapped_column(JSON)            # GeoJSON polygon


class C1SafetyEvent(Base):
    """A person or animal seen during the flight (not painted into the map)."""
    __tablename__ = "c1_safety_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("c1_analysis_runs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))           # person | animal
    label: Mapped[str] = mapped_column(String(40))
    confidence: Mapped[float] = mapped_column(Float)
    t: Mapped[float] = mapped_column(Float)
    frame_index: Mapped[int] = mapped_column(Integer)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)