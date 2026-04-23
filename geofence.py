"""
Geofence calculation using the Haversine formula.
All angles in degrees; results in metres.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


EARTH_RADIUS_M = 6_371_000.0  # mean radius in metres


@dataclass(frozen=True)
class GeoPoint:
    latitude: float
    longitude: float


@dataclass(frozen=True)
class GeofenceResult:
    is_valid: bool
    distance_meters: float
    allowed_radius: int


def haversine_distance(p1: GeoPoint, p2: GeoPoint) -> float:
    """Return the great-circle distance between two points in metres."""
    lat1, lon1 = math.radians(p1.latitude), math.radians(p1.longitude)
    lat2, lon2 = math.radians(p2.latitude), math.radians(p2.longitude)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return EARTH_RADIUS_M * c


def check_geofence(
    user_point: GeoPoint,
    branch_point: GeoPoint,
    radius_meters: int,
) -> GeofenceResult:
    """
    Validate whether *user_point* is inside the branch geofence.

    Args:
        user_point:    Location sent by the user.
        branch_point:  Registered centre of the branch.
        radius_meters: Allowed radius (from Branch.radius_meters).

    Returns:
        GeofenceResult with is_valid flag and computed distance.
    """
    distance = haversine_distance(user_point, branch_point)
    return GeofenceResult(
        is_valid=distance <= radius_meters,
        distance_meters=round(distance, 2),
        allowed_radius=radius_meters,
    )
