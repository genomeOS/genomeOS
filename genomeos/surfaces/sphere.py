"""Unit-sphere coordinates and great-circle distances for the surface fit (design §7; #333).

The kernel works in 3-D Cartesian coordinates on the unit sphere, where chordal distance is
monotone in great-circle distance (see ``genomeos.surfaces.fit``). The distances here are in km,
clipped so that antipodes give 20,015 km rather than NaN. Pure functions, with no I/O (§5).
"""

from __future__ import annotations

import numpy as np

from genomeos.surfaces.config import EARTH_RADIUS_KM


def _haversine_matrix(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Pairwise great-circle distances in km."""
    rlat, rlon = np.radians(lat), np.radians(lon)
    dlat = rlat[:, None] - rlat[None, :]
    dlon = rlon[:, None] - rlon[None, :]
    a = np.sin(dlat / 2) ** 2 + np.cos(rlat)[:, None] * np.cos(rlat)[None, :] * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _great_circle_km(lat1, lon1, lat2, lon2) -> np.ndarray:
    """Broadcasting great-circle distance in km, clipped like `_haversine_matrix` so antipodes
    give 20,015 km rather than NaN."""
    rlat1, rlat2 = np.radians(lat1), np.radians(lat2)
    a = (
        np.sin((rlat2 - rlat1) / 2) ** 2
        + np.cos(rlat1) * np.cos(rlat2) * np.sin(np.radians(np.subtract(lon2, lon1)) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def to_unit_sphere(lat: object, lon: object) -> np.ndarray:
    """(lat, lon) in degrees -> (x, y, z) on the unit sphere.

    Chordal distance in this space is monotone in great-circle distance, so an isotropic kernel
    here is isotropic on the Earth.
    """
    lat_rad = np.radians(np.asarray(lat, dtype=float))
    lon_rad = np.radians(np.asarray(lon, dtype=float))
    return np.column_stack(
        [
            np.cos(lat_rad) * np.cos(lon_rad),
            np.cos(lat_rad) * np.sin(lon_rad),
            np.sin(lat_rad),
        ]
    )
