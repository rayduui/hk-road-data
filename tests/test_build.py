import tempfile
import unittest
from pathlib import Path

from hkroad import build as b
from hkroad.geo import bearing, distance_m, grid_to_wgs84, simplify


def road(points, oneway=False, name="TEST ROAD", road_id=1):
  return b.Road(road_id, name, "測試道", 0, oneway, None, points)


NORTH = [(835000.0, 815000.0), (835000.0, 815100.0)]


class TestGeometry(unittest.TestCase):
  def test_grid_origin(self):
    # The projection origin in HK80 is 22°18'43.68"N 114°10'42.80"E, shifted to WGS84
    lat, lon = grid_to_wgs84(836694.05, 819069.80)
    self.assertAlmostEqual(lat, 22.312133 - 5.5 / 3600, places=5)
    self.assertAlmostEqual(lon, 114.178556 + 8.8 / 3600, places=5)

  def test_grid_matches_published_camera_position(self):
    # The source gives both coordinate systems for red light camera 1
    self.assertLess(distance_m(grid_to_wgs84(835288, 815443), (22.2778509, 114.1673653)), 2.5)

  def test_simplify_keeps_corners_only(self):
    self.assertEqual(simplify([(0, 0), (5, 0.1), (10, 0), (10, 10)], 0.5), [(0, 0), (10, 0), (10, 10)])

  def test_bearing(self):
    self.assertEqual(bearing((0, 0), (1, 0)), 90)


class TestOrientation(unittest.TestCase):
  def test_line_drawn_backwards_is_turned_round(self):
    self.assertEqual(b.orient(NORTH[::-1], 0, road(NORTH, oneway=True)), (NORTH, True))

  def test_both_sides_of_two_way_road(self):
    self.assertEqual(b.orient(NORTH[::-1], 0, road(NORTH)), (NORTH, False))

  def test_right_side_of_two_way_road_runs_the_other_way(self):
    self.assertEqual(b.orient(NORTH, -1, road(NORTH)), (NORTH[::-1], True))

  def test_right_side_of_one_way_road_follows_the_road(self):
    self.assertEqual(b.orient(NORTH, -1, road(NORTH, oneway=True)), (NORTH, True))


class TestCameras(unittest.TestCase):
  def test_stated_direction(self):
    for text, expected in {"X ROAD (WESTBOUND) NEAR Y": 270, "X ROAD (SOUTHEAST BOUND) AT Y": 135, "X ROAD (WB) NEAR Y": 270,
                           "X ROAD (S BOUND) NEAR Y": 180, "X ROAD (SOUTHBOUBD) NEAR Y": 180,
                           "X ROAD (KOWLOON BOUND) NEAR Y": None, "X ROAD (TO ABERDEEN) NEAR Y": None}.items():
      self.assertEqual(b.stated_direction(text), expected, text)

  def test_road_names(self):
    for description, name in {"SHATIN ROAD (NORTHBOUND) NEAR X": "SHA TIN ROAD", "KING’S ROAD (WESTBOUND) AT JUNCTION WITH X": "KING'S ROAD",
                              "DES VOEUX ROAD W. (NORTH BOUND) AT JUNCTION WITH X": "DES VOEUX ROAD WEST",
                              "CASTLE PEAK ROAD (NORTHBOUND) NEAR X": "CASTLE PEAK ROAD - KWAI CHUNG",
                              "RHS OF ARGYLE STREET (WESTBOUND) AT JUNCTION WITH X": "ARGYLE STREET"}.items():
      self.assertTrue(b.same_road(b.named_road(description), b.normalise(name)), description)
    self.assertFalse(b.same_road("TAI PO ROAD", "TAI PO TAI WO ROAD"))
    self.assertFalse(b.same_road("TAI PO ROAD", ""))

  def test_two_way_road_uses_stated_direction(self):
    index = b.RoadIndex({1: road(NORTH)})
    match = b.match_camera((835005, 815050), "TEST ROAD (SOUTHBOUND) NEAR X", index)
    self.assertEqual(match, {"road_id": 1, "bearing": 180, "bearing_source": "road"})

  def test_unknown_direction_on_two_way_road_stays_unknown(self):
    match = b.match_camera((835005, 815050), "TEST ROAD NEAR X", b.RoadIndex({1: road(NORTH)}))
    self.assertEqual((match["road_id"], match["bearing"]), (1, None))

  def test_other_road_is_not_used(self):
    match = b.match_camera((835005, 815050), "ELSEWHERE STREET (EASTBOUND) NEAR X", b.RoadIndex({1: road(NORTH)}))
    self.assertEqual(match, {"road_id": None, "bearing": 90, "bearing_source": "description"})


class TestOutput(unittest.TestCase):
  def test_names(self):
    self.assertEqual(b.clean_name("-99", "Slip Road"), "Slip Road")
    self.assertEqual(b.clean_name("–９９", ""), "")

  def test_unexpected_limit_stops_the_build(self):
    self.assertEqual(b.parse_limit({"SPEED_LIMIT": "70 km/h"}), {"limit_kph": 70})
    for value in ("", "700 km/h", "70 mph"):
      with self.assertRaises(b.BuildError):
        b.parse_limit({"SPEED_LIMIT": value})

  def test_check_rejects_bad_data(self):
    good = [{"lat": 22.3, "lon": 114.2}] * 120
    b.check({"speed_cameras": good}, None)
    with self.assertRaisesRegex(b.BuildError, "only"):
      b.check({"speed_cameras": good[:50]}, None)
    with self.assertRaisesRegex(b.BuildError, "fell"):
      b.check({"speed_cameras": good}, {"files": {"speed_cameras.json": {"records": 200}}})
    with self.assertRaisesRegex(b.BuildError, "outside"):
      b.check({"speed_cameras": good + [{"lat": 0.0, "lon": 0.0}]}, None)

  def test_same_input_gives_same_hash(self):
    with tempfile.TemporaryDirectory() as folder:
      data = {"roads": [{"id": 1}], "tolls": [{"id": 2}]}
      self.assertEqual(b.write(Path(folder) / "a", data, "2026-01-01"), b.write(Path(folder) / "b", data, "2026-01-01"))


if __name__ == "__main__":
  unittest.main()
