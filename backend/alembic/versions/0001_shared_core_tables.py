"""shared core tables: estates, fields, missions, flight_assets

Revision ID: 0001_shared_core
Revises:
Create Date: 2026-12-13
"""
from typing import Sequence, Union

import geoalchemy2
import sqlalchemy as sa
from alembic import op

revision: str = "0001_shared_core"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "estates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False, unique=True),
        sa.Column("company", sa.String(120)),
        sa.Column("location", geoalchemy2.Geometry("POINT", srid=4326, spatial_index=False)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_estates_location", "estates", ["location"], postgresql_using="gist")

    op.create_table(
        "fields",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("estate_id", sa.Integer(), sa.ForeignKey("estates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("boundary", geoalchemy2.Geometry("POLYGON", srid=4326, spatial_index=False)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("estate_id", "name", name="uq_fields_estate_name"),
    )
    op.create_index("ix_fields_estate_id", "fields", ["estate_id"])
    op.create_index("ix_fields_boundary", "fields", ["boundary"], postgresql_using="gist")

    op.create_table(
        "missions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("estate_id", sa.Integer(), sa.ForeignKey("estates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("field_id", sa.Integer(), sa.ForeignKey("fields.id", ondelete="SET NULL")),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("flown_at", sa.DateTime(timezone=True)),
        sa.Column("drone", sa.String(80)),
        sa.Column("pilot", sa.String(80)),
        sa.Column("notes", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_missions_estate_id", "missions", ["estate_id"])
    op.create_index("ix_missions_field_id", "missions", ["field_id"])

    op.create_table(
        "flight_assets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("mission_id", sa.Integer(), sa.ForeignKey("missions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("storage_key", sa.String(500), nullable=False, unique=True),
        sa.Column("original_name", sa.String(255), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('video', 'srt', 'photo', 'log', 'other')", name="ck_flight_assets_kind"),
    )
    op.create_index("ix_flight_assets_mission_id", "flight_assets", ["mission_id"])


def downgrade() -> None:
    op.drop_table("flight_assets")
    op.drop_table("missions")
    op.drop_table("fields")
    op.drop_table("estates")
    # The postgis extension is left in place on purpose (other data may use it).