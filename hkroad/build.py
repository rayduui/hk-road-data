"""Turn the Transport Department downloads into small files a car computer can load."""
import argparse
import datetime
import gzip
import hashlib
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from hkroad import sources
from hkroad.geo import angle_between, bearing, distance_m, grid_to_wgs84, segment_distance, simplify

SCHEMA_VERSION = 1
TOLERANCE_M = 0.5
ATTRIBUTION = "Contains data from the Transport Department, HKSAR Government, via DATA.GOV.HK. Provided as is, without warranty."

# Hong Kong's extent, used to reject misplaced points
LAT_RANGE, LON_RANGE = (22.13, 22.58), (113.80, 114.45)
VALID_LIMITS = {20, 30, 40, 50, 60, 70, 80, 90, 100, 110}
# A source that suddenly holds less than this is treated as broken, not as news
MINIMUM_COUNTS = {"speed_cameras": 100, "red_light_cameras": 150, "tolls": 8, "bus_lanes": 150, "speed_limits": 3000, "roads": 30000}
MAX_SHRINK = 0.2

COMPASS = {"N": 0, "NE": 45, "E": 90, "SE": 135, "S": 180, "SW": 225, "W": 270, "NW": 315}
CAMERA_ROAD_M = 40

Point = tuple[float, float]


class BuildError(Exception):
  pass


@dataclass
class Road:
  id: int
  name_en: str
  name_zh: str
  elevation: int
  oneway: bool
  route: int | None
  points: list[Point]


def clean_name(*names: str) -> str:
  """First usable name. '-99' (also in full-width digits) is the source's marker for no name."""
  for name in names:
    if name and not re.fullmatch(r"[-–－−]\s*[9９]{2}", name):
      return name
  return ""


def to_int(value: str) -> int | None:
  return int(value) if value else None


def iso_date(value: str) -> str:
  return datetime.datetime.strptime(value.split()[0], "%d/%m/%Y").date().isoformat()


def encode(points: list[Point]) -> list[list[float]]:
  return [[round(c, 6) for c in grid_to_wgs84(*p)] for p in simplify(points, TOLERANCE_M)]


def position_along(point: Point, line: list[Point]) -> float:
  best, travelled, result = math.inf, 0.0, 0.0
  for a, b in zip(line, line[1:], strict=False):
    length = math.dist(a, b)
    if (d := segment_distance(point, a, b)) < best:
      t = ((point[0] - a[0]) * (b[0] - a[0]) + (point[1] - a[1]) * (b[1] - a[1])) / length ** 2 if length else 0.0
      best, result = d, travelled + max(0.0, min(1.0, t)) * length
    travelled += length
  return result


def orient(points: list[Point], bound: int, road: Road) -> tuple[list[Point], bool]:
  """Order points in the direction of travel. Returns (points, applies in that direction only).

  The source draws these lines in either direction, so they are first aligned with the road. On a
  two-way road `bound` gives the side: 1 is left of the road's direction, -1 is right. Hong Kong
  drives on the left, so right-side features apply to traffic going the other way.
  """
  if position_along(points[0], road.points) > position_along(points[-1], road.points):
    points = points[::-1]
  if road.oneway or bound == 0:
    return points, road.oneway
  return (points if bound == 1 else points[::-1]), True


def read_roads(directory: Path) -> dict[int, Road]:
  roads = {}
  for a, points in sources.read_gml(directory / "centerlines.gml"):
    if len(points) < 2:
      continue
    road_id = int(a["ROUTE_ID"])
    roads[road_id] = Road(
      id=road_id,
      name_en=clean_name(a["STREET_ENAME"], a["ALIAS_ENAME"]),
      name_zh=clean_name(a["STREET_CNAME"], a["ALIAS_CNAME"]),
      elevation=int(a["ELEVATION"] or 0),
      oneway=a["TRAVEL_DIRECTION"] == "3",
      route=to_int(a["ROUTE_NUM"]),
      points=points,
    )
  return roads


def line_record(attributes: dict[str, str], points: list[Point], road: Road) -> dict:
  points, oneway = orient(points, int(attributes["BOUND"] or 0), road)
  return {"road_id": road.id, "name_en": road.name_en, "name_zh": road.name_zh, "elevation": road.elevation,
          "oneway": oneway, "points": encode(points)}


def build_lines(directory: Path, name: str, id_field: str, roads: dict[int, Road], extra) -> list[dict]:
  records, orphans = [], 0
  for a, points in sources.read_gml(directory / f"{name}.gml"):
    road = roads.get(int(a["ROAD_ROUTE_ID"]))
    if road is None or len(points) < 2:
      orphans += 1
      continue
    records.append({"id": int(a[id_field]), **extra(a), **line_record(a, points, road)})
  if orphans > 0.02 * (len(records) + orphans):
    raise BuildError(f"{name}: {orphans} records do not match a road")
  return sorted(records, key=lambda r: r["id"])


def parse_limit(a: dict[str, str]) -> dict:
  match = re.fullmatch(r"(\d+)\s*km/h", a["SPEED_LIMIT"])
  if match is None or int(match.group(1)) not in VALID_LIMITS:
    raise BuildError(f"unexpected speed limit {a['SPEED_LIMIT']!r}")
  return {"limit_kph": int(match.group(1))}


def parse_bus_lane(a: dict[str, str]) -> dict:
  # days: Y/N for Monday to Sunday, then public holidays
  return {"hours": a["TIME_ZONE"], "days": a["EFFECTIVE_DAY"]}


def stated_direction(description: str) -> int | None:
  """Compass direction written in a camera description, such as '(SOUTHEAST BOUND)' or '(WB)'."""
  text = description.upper()
  if match := re.search(r"\b(NORTH|SOUTH)?[\s-]?(EAST|WEST)?[\s-]?BOU", text):
    letters = "".join(word[0] for word in match.groups() if word)
    if letters:
      return COMPASS[letters]
  if match := re.search(r"\(([NSEW]{1,2}) ?B(?:OUND)?\)", text):
    return COMPASS.get(match.group(1))
  return None


def normalise(text: str) -> str:
  """Street name reduced to comparable words, as the camera lists and the road network spell them differently."""
  text = text.upper().replace("’", "'").replace("SHATIN", "SHA TIN")
  text = re.sub(r"\bRD\b", "ROAD", text)
  text = re.sub(r"\bROAD ([NSEWC])\.", lambda m: "ROAD " + {"N": "NORTH", "S": "SOUTH", "E": "EAST", "W": "WEST", "C": "CENTRAL"}[m.group(1)], text)
  return " ".join(re.findall(r"[A-Z0-9']+", text))


def named_road(description: str) -> str:
  """The road a camera description starts with, without the direction and landmark after it."""
  text = re.sub(r"^[LR]HS OF ", "", description.upper())
  return normalise(re.split(r"\(|\bNEAR|\bAT JUNCTION|\bOPPOSITE", text)[0])


def same_road(a: str, b: str) -> bool:
  """True when one name is the other, or the other plus a district such as 'CASTLE PEAK ROAD - TAI LAM'."""
  return bool(a and b) and (f"{a} ".startswith(f"{b} ") or f"{b} ".startswith(f"{a} "))


class RoadIndex:
  """Grid lookup of road segments near a point."""
  CELL = 100.0

  def __init__(self, roads: dict[int, Road]):
    self.cells: dict[tuple[int, int], set[tuple[int, int]]] = defaultdict(set)
    self.roads = roads
    for road in roads.values():
      for i, (a, b) in enumerate(zip(road.points, road.points[1:], strict=False)):
        steps = int(math.dist(a, b) // self.CELL) + 1
        for s in range(steps + 1):
          x, y = a[0] + (b[0] - a[0]) * s / steps, a[1] + (b[1] - a[1]) * s / steps
          self.cells[int(x // self.CELL), int(y // self.CELL)].add((road.id, i))

  def near(self, p: Point, radius: float):
    cx, cy = int(p[0] // self.CELL), int(p[1] // self.CELL)
    for key in {k for x in (-1, 0, 1) for y in (-1, 0, 1) for k in self.cells.get((cx + x, cy + y), ())}:
      road = self.roads[key[0]]
      a, b = road.points[key[1]], road.points[key[1] + 1]
      if (d := segment_distance(p, a, b)) <= radius:
        yield d, road, bearing(a, b)


def match_camera(p: Point, description: str, index: RoadIndex) -> dict:
  """Find the road a camera watches and the bearing of the traffic it faces.

  Only roads named in the description are used. Without that, or without a clear direction,
  the fields stay null so that a consumer can tell 'unknown' from 'known'.
  """
  name = named_road(description)
  stated = stated_direction(description)
  best: tuple[float, Road, float | None] | None = None
  for d, road, heading in index.near(p, CAMERA_ROAD_M):
    if not same_road(name, normalise(road.name_en)):
      continue
    options = [heading] if road.oneway else [heading, (heading + 180) % 360]
    if stated is not None:
      heading = min(options, key=lambda h: angle_between(h, stated))
      if angle_between(heading, stated) > 80:
        continue
    elif not road.oneway:
      heading = None
    if best is None or d < best[0]:
      best = d, road, heading
  if best is None:
    return {"road_id": None, "bearing": stated, "bearing_source": "description" if stated is not None else None}
  _, road, heading = best
  return {"road_id": road.id, "bearing": None if heading is None else round(heading) % 360,
          "bearing_source": None if heading is None else "road"}


def build_cameras(directory: Path, name: str, id_field: str, index: RoadIndex, limits: dict[int, list]) -> list[dict]:
  records = []
  for a, (lat, lon) in sources.read_kmz(directory / f"{name}.kmz"):
    p = float(a["X_COOR"]), float(a["Y_COOR"])
    # The source gives both coordinate systems, which checks our own conversion
    if distance_m((lat, lon), grid_to_wgs84(*p)) > 10:
      raise BuildError(f"{name} {a[id_field]}: the two positions given do not agree")
    camera = {"id": int(a[id_field]), "lat": round(lat, 6), "lon": round(lon, 6),
              "description_en": a["SITE_DESC_ENG"], "description_zh": a["SITE_DESC_CHI"],
              **match_camera(p, a["SITE_DESC_ENG"], index)}
    nearby = [(min(segment_distance(p, u, v) for u, v in zip(line, line[1:], strict=False)), limit)
              for limit, line in limits.get(camera["road_id"], ())]
    camera["limit_kph"] = min(nearby)[1] if nearby and min(nearby)[0] <= CAMERA_ROAD_M else None
    records.append(camera)
  return sorted(records, key=lambda r: r["id"])


def build_tolls(directory: Path) -> list[dict]:
  points = {}
  for a, p in sources.read_gml(directory / "traffic_features.gml"):
    if a["FEATURE_TYPE"] == "3":
      lat, lon = grid_to_wgs84(*p[0])
      points[a["FEATURE_ID"]] = {"lat": round(lat, 6), "lon": round(lon, 6), "road_id": to_int(a["RD_ID_1"])}

  tunnels: dict[str, dict] = {}
  for filename in ("tolls.csv", "tolls_time_varying.csv"):
    for row in sources.read_csv(directory / filename):
      if not row["TUNNEL_BRIDGE_NAME"]:
        continue
      tunnel = tunnels.setdefault(row["TUNNEL_BRIDGE_NAME"], {
        "name_en": row["TUNNEL_BRIDGE_NAME"], "name_zh": row["TUNNEL_BRIDGE_CHINESE_NAME"],
        "toll_points": [points[i] for i in (row["FEATURE_ID_1"], row["FEATURE_ID_2"]) if i in points], "rates": []})
      rate = {"vehicle": row["VEHICLE_CLASS_DESCRIPTION"], "effective": iso_date(row["EFFECTIVE_DATE"])}
      if filename == "tolls.csv":
        rate["hkd"] = float(row["CONCESS_TOLL"] or row["GAZETTED_TOLL"])
      else:
        # days: A is Monday to Saturday except public holidays, B is Sundays and public holidays
        rate |= {"hkd": float(row["GAZETTED_TOLL"]), "days": row["DAY_OF_WEEK"], "from": row["START_TIME"], "to": row["END_TIME"]}
      tunnel["rates"].append(rate)
  return [tunnels[k] for k in sorted(tunnels)]


def check(datasets: dict[str, list], previous: dict | None) -> None:
  """Refuse to publish data that looks broken."""
  for name, records in datasets.items():
    if len(records) < MINIMUM_COUNTS[name]:
      raise BuildError(f"{name}: only {len(records)} records")
    before = (previous or {}).get("files", {}).get(file_name(name), {}).get("records", 0)
    if len(records) < before * (1 - MAX_SHRINK):
      raise BuildError(f"{name}: fell from {before} to {len(records)} records")
    for record in records:
      positions = record.get("points") or [[p["lat"], p["lon"]] for p in record.get("toll_points", [record])]
      if not positions:
        raise BuildError(f"{name}: {record.get('name_en')} has no position")
      for lat, lon in positions:
        if not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LON_RANGE[0] <= lon <= LON_RANGE[1]):
          raise BuildError(f"{name}: position {lat}, {lon} is outside Hong Kong")


def file_name(dataset: str) -> str:
  return f"{dataset}.json.gz" if dataset in ("speed_limits", "roads") else f"{dataset}.json"


def write(output: Path, datasets: dict[str, list], data_date: str) -> dict:
  output.mkdir(parents=True, exist_ok=True)
  files = {}
  for name, records in datasets.items():
    # One record per line keeps diffs of the committed files readable
    body = ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in records)
    header = json.dumps({"schema_version": SCHEMA_VERSION, "attribution": ATTRIBUTION}, ensure_ascii=False)[:-1]
    content = f'{header}, "records": [\n{body}\n]}}\n'.encode()
    target = output / file_name(name)
    target.write_bytes(gzip.compress(content, 9, mtime=0) if target.suffix == ".gz" else content)
    data = target.read_bytes()
    files[target.name] = {"records": len(records), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
  manifest = {"schema_version": SCHEMA_VERSION, "road_network_date": data_date, "attribution": ATTRIBUTION, "files": files}
  (output / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
  return manifest


def build(directory: Path, output: Path, previous: dict | None) -> dict:
  roads = read_roads(directory)
  raw_limits: dict[int, list] = defaultdict(list)
  for a, points in sources.read_gml(directory / "speed_limits.gml"):
    raw_limits[int(a["ROAD_ROUTE_ID"])].append((parse_limit(a)["limit_kph"], points))
  index = RoadIndex(roads)

  datasets = {
    "speed_cameras": build_cameras(directory, "speed_cameras", "SEC_ID", index, raw_limits),
    "red_light_cameras": build_cameras(directory, "red_light_cameras", "RLC_ID", index, raw_limits),
    "tolls": build_tolls(directory),
    "bus_lanes": build_lines(directory, "bus_lanes", "BUS_ONLY_LANE_ID", roads, parse_bus_lane),
    "speed_limits": build_lines(directory, "speed_limits", "SPEED_LIMIT_ID", roads, parse_limit),
    "roads": [{"id": r.id, "name_en": r.name_en, "name_zh": r.name_zh, "elevation": r.elevation, "oneway": r.oneway,
               "route": r.route, "points": encode(r.points)} for r in sorted(roads.values(), key=lambda r: r.id)],
  }
  check(datasets, previous)
  return write(output, datasets, sources.read_data_date(directory / "data_date.csv"))


def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--downloads", type=Path, default=Path("downloads"))
  parser.add_argument("--output", type=Path, default=Path("dist"))
  parser.add_argument("--previous", type=Path, default=Path("latest/manifest.json"), help="manifest of the last release")
  parser.add_argument("--skip-download", action="store_true", help="reuse files already in the downloads folder")
  args = parser.parse_args()

  if not args.skip_download:
    sources.download(args.downloads)
  previous = json.loads(args.previous.read_text(encoding="utf-8")) if args.previous.exists() else None
  manifest = build(args.downloads, args.output, previous)
  for name, info in manifest["files"].items():
    print(f"{name}: {info['records']:,} records, {info['bytes']:,} bytes")


if __name__ == "__main__":
  main()
