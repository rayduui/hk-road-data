"""Where the data comes from, and readers for the formats the Transport Department uses."""
import csv
import io
import re
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from pathlib import Path

ROADS = "https://static.data.gov.hk/td/road-network-v2"
TD = "https://www.td.gov.hk/datagovhk_td"

SOURCES = {
  "speed_cameras.kmz": f"{TD}/locations-of-sec/resources/locations_of_sec.kmz",
  "red_light_cameras.kmz": f"{TD}/junctions-with-rlc/resources/junctions_with_rlc.kmz",
  "data_date.csv": f"{ROADS}/DATA_LAST_UPDATED_DATE.csv",
  "tolls.csv": f"{ROADS}/TUN_BRIDGE_TOLL.csv",
  "tolls_time_varying.csv": f"{ROADS}/TUN_BRIDGE_TV_TOLL.csv",
  "traffic_features.gml": f"{ROADS}/TRAFFIC_FEATURES.gml",
  "bus_lanes.gml": f"{ROADS}/BUS_ONLY_LANE.gml",
  "speed_limits.gml": f"{ROADS}/SPEED_LIMIT.gml",
  "centerlines.gml": f"{ROADS}/CENTERLINE.gml",
}

_GEN = "{http://www.opengis.net/citygml/generics/2.0}"
_GML = "{http://www.opengis.net/gml}"
_KML = "{http://www.opengis.net/kml/2.2}"

Point = tuple[float, float]


def download(directory: Path, attempts: int = 4) -> None:
  directory.mkdir(parents=True, exist_ok=True)
  for name, url in SOURCES.items():
    target, part = directory / name, directory / f"{name}.part"
    for attempt in range(1, attempts + 1):
      try:
        request = urllib.request.Request(url, headers={"User-Agent": "road-data-builder/1"})
        with urllib.request.urlopen(request, timeout=120) as response, part.open("wb") as out:
          expected = response.headers.get("Content-Length")
          shutil.copyfileobj(response, out, 1 << 20)
        if expected and part.stat().st_size != int(expected):
          raise OSError(f"got {part.stat().st_size} of {expected} bytes")
        part.replace(target)
        print(f"downloaded {name}: {target.stat().st_size:,} bytes")
        break
      except OSError as error:
        if attempt == attempts:
          raise
        print(f"{name}: {error}; retrying")
        time.sleep(15 * attempt)


def read_gml(path: Path) -> Iterator[tuple[dict[str, str], list[Point]]]:
  """Yield (attributes, [(easting, northing), ...]) per feature without loading the whole file."""
  root = None
  for event, element in ET.iterparse(path, events=("start", "end")):
    if root is None:
      root = element
    if event != "end" or element.tag != f"{_GEN}GenericCityObject":
      continue
    attributes = {a.get("name"): (a.findtext(f"{_GEN}value") or "").strip() for a in element if a.get("name")}
    points: list[Point] = []
    for node in element.iter():
      if node.tag in (f"{_GML}posList", f"{_GML}pos"):
        numbers = [float(n) for n in (node.text or "").split()]
        for point in zip(numbers[::2], numbers[1::2], strict=True):
          if not points or points[-1] != point:
            points.append(point)
    yield attributes, points
    root.clear()


def read_kmz(path: Path) -> Iterator[tuple[dict[str, str], Point]]:
  """Yield (attributes, (latitude, longitude)) per placemark."""
  with zipfile.ZipFile(path) as archive:
    name = next(n for n in archive.namelist() if n.endswith(".kml"))
    root = ET.fromstring(archive.read(name))
  for placemark in root.iter(f"{_KML}Placemark"):
    attributes = {d.get("name"): (d.text or "").strip() for d in placemark.iter(f"{_KML}SimpleData")}
    longitude, latitude = placemark.find(f".//{_KML}coordinates").text.strip().split(",")[:2]
    yield attributes, (float(latitude), float(longitude))


def read_csv(path: Path) -> list[dict[str, str]]:
  reader = csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig")))
  return [{k: (v or "").strip() for k, v in row.items() if k} for row in reader]


def read_data_date(path: Path) -> str:
  match = re.search(r"\d{4}-\d{2}-\d{2}", path.read_text(encoding="utf-8-sig"))
  if match is None:
    raise ValueError("no revision date in the road network date file")
  return match.group()
