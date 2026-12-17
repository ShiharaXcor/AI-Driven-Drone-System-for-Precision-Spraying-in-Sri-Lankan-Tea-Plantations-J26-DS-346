"""Shared GIS layers of an estate: field boundaries, water, buildings, roads,
manual no-spray zones. Used by C1 (final spray map) and later by C3 (routes).
"""
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from src.database import Base

GIS_LAYERS = ("field_boundary", "water", "building", "road", "no_spray", "other")

# Default no-spray buffer (metres) per layer. PLACEHOLDERS: replace with TRI guidance.
DEFAULT_BUFFERS_M = {
    "field_boundary": 0.0,
    "water": 10.0,
    "building": 10.0,
    "road": 2.0,
    "no_spray": 0.0,
    "other": 0.0,
}


class GisFeature(Base):
    __tablename__ = "gis_features"
    __table_args__ = (
        CheckConstraint(f"layer IN {GIS_LAYERS}", name="ck_gis_features_layer"),
        Index("ix_gis_features_geom", "geom", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    estate_id: Mapped[int] = mapped_column(ForeignKey("estates.id", ondelete="CASCADE"), index=True)
    layer: Mapped[str] = mapped_column(String(20))
    name: Mapped[str | None] = mapped_column(String(120))
    buffer_m: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str | None] = mapped_column(String(120))     # e.g. "QGIS digitising", "OSM"
    geom = mapped_column(Geometry("GEOMETRY", srid=4326, spatial_index=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())