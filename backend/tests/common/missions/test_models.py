import uuid

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import Point, Polygon
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from src.common.missions.models import Estate, Field, FlightAsset, Mission

# A small field near Talawakele (lon, lat)
FIELD = Polygon([(80.6580, 6.9490), (80.6600, 6.9490), (80.6600, 6.9510), (80.6580, 6.9510)])


def make_estate(db):
    estate = Estate(name=f"Test Estate {uuid.uuid4().hex[:8]}", company="Test Co",
                    location=from_shape(Point(80.659, 6.950), srid=4326))
    db.add(estate)
    db.flush()
    return estate


def test_estate_field_mission_asset_chain(db_session):
    estate = make_estate(db_session)
    field = Field(estate=estate, name="Block A", boundary=from_shape(FIELD, srid=4326))
    mission = Mission(estate=estate, field=field, name="Mapping flight 1", drone="DJI Mini 3")
    mission.assets.append(FlightAsset(kind="video", storage_key="missions/x/a.mp4",
                                      original_name="DJI_0001.MP4", size_bytes=123, sha256="0" * 64))
    db_session.add(mission)
    db_session.flush()

    loaded = db_session.get(Mission, mission.id)
    assert loaded.estate.name.startswith("Test Estate")
    assert loaded.field.name == "Block A"
    assert loaded.assets[0].kind == "video"


def test_postgis_point_in_field(db_session):
    """PostGIS works: is a GPS point inside the field boundary?"""
    estate = make_estate(db_session)
    field = Field(estate=estate, name="Block A", boundary=from_shape(FIELD, srid=4326))
    db_session.add(field)
    db_session.flush()

    inside = func.ST_SetSRID(func.ST_MakePoint(80.6590, 6.9500), 4326)
    outside = func.ST_SetSRID(func.ST_MakePoint(80.6700, 6.9500), 4326)
    assert db_session.scalar(select(func.ST_Contains(Field.boundary, inside)).where(Field.id == field.id))
    assert not db_session.scalar(select(func.ST_Contains(Field.boundary, outside)).where(Field.id == field.id))


def test_geometry_round_trip(db_session):
    estate = make_estate(db_session)
    db_session.expire_all()
    point = to_shape(db_session.get(Estate, estate.id).location)
    assert (point.x, point.y) == pytest.approx((80.659, 6.950))


def test_deleting_estate_deletes_its_missions(db_session):
    estate = make_estate(db_session)
    mission = Mission(estate=estate, name="m")
    db_session.add(mission)
    db_session.flush()
    mission_id = mission.id
    db_session.delete(estate)
    db_session.flush()
    db_session.expire_all()
    assert db_session.get(Mission, mission_id) is None


def test_unknown_asset_kind_is_rejected(db_session):
    estate = make_estate(db_session)
    mission = Mission(estate=estate, name="m")
    mission.assets.append(FlightAsset(kind="music", storage_key="k/x.mp3", original_name="x.mp3",
                                      size_bytes=1, sha256="0" * 64))
    db_session.add(mission)
    with pytest.raises(IntegrityError):
        db_session.flush()