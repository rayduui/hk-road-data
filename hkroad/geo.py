"""Geometry helpers: Hong Kong 1980 Grid conversion, line simplification, bearings."""
import math

# Hong Kong 1980 Grid (EPSG:2326), from the Lands Department's
# "Explanatory Notes on Geodetic Datums in Hong Kong".
_A = 6378388.0               # International (Hayford) 1910 ellipsoid
_F = 1 / 297.0
_E2 = 2 * _F - _F * _F
_N0, _E0 = 819069.80, 836694.05
_LAT0 = math.radians(22 + 18 / 60 + 43.68 / 3600)
_LON0 = math.radians(114 + 10 / 60 + 42.80 / 3600)
# HK80 geodetic -> WGS84 geodetic, good to about a metre across the territory
_DLAT, _DLON = -5.5 / 3600, 8.8 / 3600


def _meridian(lat: float) -> float:
  e4 = _E2 * _E2
  a0 = 1 - _E2 / 4 - 3 * e4 / 64
  a2 = 3 / 8 * (_E2 + e4 / 4)
  a4 = 15 / 256 * e4
  return _A * (a0 * lat - a2 * math.sin(2 * lat) + a4 * math.sin(4 * lat))


_M0 = _meridian(_LAT0)


def grid_to_wgs84(easting: float, northing: float) -> tuple[float, float]:
  """HK 1980 Grid metres -> (latitude, longitude) in WGS84 degrees."""
  de = easting - _E0
  m = northing - _N0 + _M0
  lat = _LAT0 + (northing - _N0) / _A
  for _ in range(6):
    lat += (m - _meridian(lat)) / _A

  t = math.tan(lat)
  w = 1 - _E2 * math.sin(lat) ** 2
  nu = _A / math.sqrt(w)
  rho = _A * (1 - _E2) / w ** 1.5
  psi = nu / rho
  x = de / nu
  lat_hk = lat - t * nu / rho * x * x / 2
  lon_hk = _LON0 + (x - x ** 3 / 6 * (psi + 2 * t * t)) / math.cos(lat)
  return math.degrees(lat_hk) + _DLAT, math.degrees(lon_hk) + _DLON


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
  """Small-distance separation of two (lat, lon) points, in metres."""
  k = 111320.0
  return math.hypot((a[0] - b[0]) * k, (a[1] - b[1]) * k * math.cos(math.radians(a[0])))


def simplify(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
  """Douglas-Peucker on grid metres. The first and last points are always kept."""
  if len(points) < 3:
    return points
  keep = [False] * len(points)
  keep[0] = keep[-1] = True
  stack = [(0, len(points) - 1)]
  limit = tolerance * tolerance
  while stack:
    first, last = stack.pop()
    ax, ay = points[first]
    dx, dy = points[last][0] - ax, points[last][1] - ay
    length2 = dx * dx + dy * dy
    worst, index = limit, 0
    for i in range(first + 1, last):
      px, py = points[i][0] - ax, points[i][1] - ay
      t = max(0.0, min(1.0, (px * dx + py * dy) / length2)) if length2 else 0.0
      d2 = (px - t * dx) ** 2 + (py - t * dy) ** 2
      if d2 > worst:
        worst, index = d2, i
    if index:
      keep[index] = True
      stack += [(first, index), (index, last)]
  return [p for p, k in zip(points, keep, strict=True) if k]


def segment_distance(p, a, b) -> float:
  dx, dy = b[0] - a[0], b[1] - a[1]
  length2 = dx * dx + dy * dy
  t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2)) if length2 else 0.0
  return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def bearing(a, b) -> float:
  """Compass bearing from a to b, both (easting, northing)."""
  return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360


def angle_between(a: float, b: float) -> float:
  return abs((a - b + 180) % 360 - 180)
