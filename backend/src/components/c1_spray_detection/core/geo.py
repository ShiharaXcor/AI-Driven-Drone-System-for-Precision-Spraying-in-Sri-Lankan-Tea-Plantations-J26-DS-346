"""
Pixel -> position on the ground.

Assumptions (state them in the report):
  * the camera points straight down (gimbal -90 deg)
  * the top of the image is the drone's forward direction
  * the ground under the drone is flat, at `rel_alt - ground_offset_m` below the camera

Positions are computed in UTM metres (so a 2 m grid really is 2 m), then
converted back to latitude/longitude for maps.
"""
import math

import numpy as np
from pyproj import Transformer

from src.components.c1_spray_detection.core.telemetry import Pose


def utm_epsg(lon: float, lat: float) -> int:
    """EPSG code of the UTM zone for a point (Sri Lanka = 32644, zone 44N)."""
    zone = int((lon + 180) // 6) + 1
    return (32600 if lat >= 0 else 32700) + zone


class GeoProjector:
    def __init__(self, epsg: int, camera: dict):
        self.epsg = epsg
        self.camera = camera
        self._to_utm = Transformer.from_crs(4326, epsg, always_xy=True)
        self._to_lonlat = Transformer.from_crs(epsg, 4326, always_xy=True)

    @classmethod
    def for_point(cls, lon: float, lat: float, camera: dict) -> "GeoProjector":
        return cls(utm_epsg(lon, lat), camera)

    # ---- conversions ----
    def to_utm(self, lon, lat):
        return self._to_utm.transform(lon, lat)

    def to_lonlat(self, easting, northing):
        return self._to_lonlat.transform(easting, northing)

    # ---- camera geometry ----
    def height_m(self, pose: Pose) -> float:
        if pose.rel_alt is None:
            raise ValueError("Pose has no altitude: cannot project pixels to the ground")
        height = pose.rel_alt - self.camera["ground_offset_m"]
        if height <= 0.5:
            raise ValueError(f"Camera height {height:.2f} m is too low to project")
        return height

    def metres_per_pixel(self, image_width: int, pose: Pose) -> float:
        ground_width = 2 * self.height_m(pose) * math.tan(math.radians(self.camera["hfov_deg"]) / 2)
        return ground_width / image_width

    def pixels_to_utm(self, us, vs, image_width: int, image_height: int, pose: Pose):
        """Pixel columns `us` and rows `vs` (arrays) -> UTM easting, northing arrays."""
        mpp = self.metres_per_pixel(image_width, pose)
        right = (np.asarray(us, dtype=np.float64) - image_width / 2) * mpp   # to the drone's right
        forward = (image_height / 2 - np.asarray(vs, dtype=np.float64)) * mpp  # ahead of the drone

        h = math.radians(pose.heading_deg)       # 0 = north, clockwise
        east = right * math.cos(h) + forward * math.sin(h)
        north = -right * math.sin(h) + forward * math.cos(h)

        e0, n0 = self.to_utm(pose.lon, pose.lat)
        return e0 + east, n0 + north

    def pixels_to_lonlat(self, us, vs, image_width: int, image_height: int, pose: Pose):
        e, n = self.pixels_to_utm(us, vs, image_width, image_height, pose)
        return self.to_lonlat(e, n)