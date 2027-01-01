"""Shared tables used by ALL components.

estates -> fields -> missions -> flight_assets (raw files, never changed)
Component tables (c1_..., c2_..., ...) link to missions.id.
Geometry is stored as WGS84 longitude/latitude (SRID 4326).
"""
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database import Base

ASSET_KINDS = ("video", "srt", "photo", "log", "other")


class Estate(Base):
    __tablename__ = "estates"
    __table_args__ = (Index("ix_estates_location", "location", postgresql_using="gist"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    company: Mapped[str | None] = mapped_column(String(120))
    location = mapped_column(Geometry("POINT", srid=4326, spatial_index=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    fields: Mapped[list["Field"]] = relationship(back_populates="estate", cascade="all, delete-orphan")
    missions: Mapped[list["Mission"]] = relationship(back_populates="estate", cascade="all, delete-orphan")


class Field(Base):
    __tablename__ = "fields"
    __table_args__ = (
        UniqueConstraint("estate_id", "name", name="uq_fields_estate_name"),
        Index("ix_fields_boundary", "boundary", postgresql_using="gist"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    estate_id: Mapped[int] = mapped_column(ForeignKey("estates.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    boundary = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=False), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    estate: Mapped[Estate] = relationship(back_populates="fields")


class Mission(Base):
    __tablename__ = "missions"

    id: Mapped[int] = mapped_column(primary_key=True)
    estate_id: Mapped[int] = mapped_column(ForeignKey("estates.id", ondelete="CASCADE"), index=True)
    field_id: Mapped[int | None] = mapped_column(ForeignKey("fields.id", ondelete="SET NULL"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    flown_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    drone: Mapped[str | None] = mapped_column(String(80))
    pilot: Mapped[str | None] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    estate: Mapped[Estate] = relationship(back_populates="missions")
    field: Mapped[Field | None] = relationship()
    assets: Mapped[list["FlightAsset"]] = relationship(back_populates="mission", cascade="all, delete-orphan")


class FlightAsset(Base):
    """A raw file from a flight (video, .SRT, photo, log). Saved once, never changed."""
    __tablename__ = "flight_assets"
    __table_args__ = (
        CheckConstraint(f"kind IN {ASSET_KINDS}", name="ck_flight_assets_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    mission_id: Mapped[int] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    original_name: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    mission: Mapped[Mission] = relationship(back_populates="assets")