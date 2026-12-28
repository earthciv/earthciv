"""Tests for the world map's country outlines (web/data/world-outlines.json, built by
pipeline/build_world_outlines.py): every country's name is drawn on that country."""

import json
import unittest
from pathlib import Path

from pipeline import build_world_outlines as wo

ROOT = Path(__file__).resolve().parents[1]
OUTLINES_PATH = ROOT / "web" / "data" / "world-outlines.json"


def _area(flat: list[float]) -> float:
    return wo._ring_area(list(zip(flat[0::2], flat[1::2])))


def _holding(x: float, y: float) -> list[str]:
    """The countries whose drawn outline holds a point."""
    countries = json.loads(OUTLINES_PATH.read_text(encoding="utf-8"))["countries"]
    return [c["id"] for c in countries if any(wo._in_ring(x, y, ring) for ring in c["rings"])]


class LabelPointTest(unittest.TestCase):
    def test_every_name_is_drawn_on_its_own_country(self):
        countries = json.loads(OUTLINES_PATH.read_text(encoding="utf-8"))["countries"]
        off = [
            f"{c['id']} {c['name']} {c['center']}"
            for c in countries
            if any(_area(ring) > 0 for ring in c["rings"])
            and not any(wo._in_ring(c["center"][0], c["center"][1], ring) for ring in c["rings"])
        ]
        self.assertEqual(off, [], "these countries' names are drawn off the country")

    def test_a_box_centre_off_the_country_moves_inside_it(self):
        # A C-shaped country whose bounding-box centre, (5, 5), is in the gap of the C.
        ring = [0, 0, 10, 0, 10, 2, 2, 2, 2, 8, 10, 8, 10, 10, 0, 10]
        self.assertFalse(wo._in_ring(5, 5, ring))
        x, y = wo._label_point([5.0, 5.0], [ring])
        self.assertTrue(wo._in_ring(x, y, ring), (x, y))

    def test_a_box_centre_on_the_country_stays(self):
        square = [0, 0, 4, 0, 4, 4, 0, 4]
        self.assertEqual(wo._label_point([2.0, 2.0], [square]), [2.0, 2.0])


class CrimeaTest(unittest.TestCase):
    """Crimea, Sevastopol included, is drawn as part of Ukraine (pipeline/build_world_outlines.py's docstring)."""

    PLACES = {"Simferopol": (34.1, 44.95), "Sevastopol": (33.52, 44.6), "Kerch": (36.47, 45.36),
              "Yevpatoria": (33.37, 45.19)}

    def test_crimea_is_in_ukraines_outline_with_kyiv_and_not_in_russias(self):
        countries = {c["id"]: c for c in json.loads(OUTLINES_PATH.read_text(encoding="utf-8"))["countries"]}
        with_kyiv = [ring for ring in countries["UA"]["rings"] if wo._in_ring(30.52, 50.45, ring)]
        self.assertEqual(len(with_kyiv), 1)
        for name, (x, y) in self.PLACES.items():
            self.assertTrue(wo._in_ring(x, y, with_kyiv[0]), f"{name} is not in Ukraine's outline")
            self.assertFalse(any(wo._in_ring(x, y, ring) for ring in countries["RU"]["rings"]), f"{name} is in Russia's")

    def test_two_rings_sharing_a_border_join_into_one(self):
        left = [[0, 0], [0, 2], [1, 2], [1, 1], [1, 0], [0, 0]]
        right = [[1, 0], [1, 1], [1, 2], [2, 2], [2, 0], [1, 0]]  # shares the edge x = 1, wound the same way
        joined = wo._join_rings(left, right)
        self.assertEqual(joined[0], joined[-1])
        self.assertNotIn([1.0, 1.0], joined)  # the shared edge's inner point is gone
        flat = [v for p in joined[:-1] for v in p]
        self.assertEqual(_area(flat), 4.0)
        self.assertTrue(wo._in_ring(0.5, 1, flat) and wo._in_ring(1.5, 1, flat))
        # Wound the other way, the second ring joins the same.
        self.assertEqual(_area([v for p in wo._join_rings(left, right[::-1])[:-1] for v in p]), 4.0)

    def test_rings_with_no_border_in_common_are_not_joined(self):
        self.assertEqual(wo._join_rings([[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]],
                                        [[5, 5], [5, 6], [6, 6], [6, 5], [5, 5]]), [])


class GazaTest(unittest.TestCase):
    """The Gaza Strip is as small as the islets left out, but is kept (pipeline/build_world_outlines.py's docstring)."""

    STRIP = {"Gaza City": (34.467, 31.502), "Khan Yunis": (34.303, 31.346), "Rafah": (34.25, 31.297),
             "Deir al-Balah": (34.352, 31.417)}
    BESIDE = {"Ashkelon": ("IL", 34.572, 31.669), "Sderot": ("IL", 34.597, 31.525), "Arish": ("EG", 33.8, 31.13)}

    def test_the_strip_is_in_palestines_outline_and_in_no_other(self):
        for name, (x, y) in self.STRIP.items():
            self.assertEqual(_holding(x, y), ["PS"], name)
        for name, (country, x, y) in self.BESIDE.items():
            self.assertEqual(_holding(x, y), [country], name)

    def test_simplifying_a_line_keeps_a_fixed_point(self):
        line = [(0.0, 0.0), (1.0, 0.05), (2.0, 0.0), (3.0, 0.05), (4.0, 0.0)]
        self.assertEqual(wo._rdp(line, 0.22), [line[0], line[4]])
        self.assertEqual(wo._rdp(line, 0.22, frozenset([line[1]])), [line[0], line[1], line[4]])


class GolanTest(unittest.TestCase):
    """The Golan is drawn as part of Syria (pipeline/build_world_outlines.py's docstring)."""

    GOLAN = {"Qazrin": (35.69, 32.99), "Majdal Shams": (35.77, 33.27), "Fiq": (35.70, 32.78),
             "Merom Golan": (35.775, 33.134)}
    BESIDE = {"Tiberias": ("IL", 35.53, 32.79), "En Gev": ("IL", 35.639, 32.783), "Gadot": ("IL", 35.619, 33.017),
              "Dan": ("IL", 35.652, 33.239), "Qiryat Shemona": ("IL", 35.57, 33.21), "Bet She'an": ("IL", 35.5, 32.5),
              "Quneitra": ("SY", 35.824, 33.126), "Daraa": ("SY", 36.1, 32.62), "Irbid": ("JO", 35.85, 32.55),
              "Jericho": ("PS", 35.45, 31.86), "Marjayoun": ("LB", 35.59, 33.36)}

    def test_the_golan_is_in_syrias_outline_with_damascus_and_not_in_israels(self):
        countries = {c["id"]: c for c in json.loads(OUTLINES_PATH.read_text(encoding="utf-8"))["countries"]}
        (with_damascus,) = [ring for ring in countries["SY"]["rings"] if wo._in_ring(36.29, 33.51, ring)]
        for name, (x, y) in self.GOLAN.items():
            self.assertEqual(_holding(x, y), ["SY"], name)
            self.assertTrue(wo._in_ring(x, y, with_damascus), f"{name} is cut off from the rest of Syria")
        for name, (country, x, y) in self.BESIDE.items():
            self.assertEqual(_holding(x, y), [country], name)

    def test_a_line_cuts_a_ring_into_two(self):
        square = [[0, 0], [0, 4], [4, 4], [4, 0], [2, 0], [0, 0]]
        parts = wo._cut_ring(square, ((2.0, 0.0), (3.0, 2.0), (4.0, 4.0)))
        self.assertEqual([(ring[0], ring[-1]) for ring in parts], [([4.0, 4.0], [4.0, 4.0]), ([2.0, 0.0], [2.0, 0.0])])
        flat = [[v for p in ring[:-1] for v in p] for ring in parts]
        self.assertEqual(sorted(map(_area, flat)), [4.0, 12.0])
        self.assertEqual([wo._in_ring(1, 2, f) for f in flat], [True, False])
        # The two parts share only the line, so they join back into the square.
        self.assertEqual(_area([v for p in wo._join_rings(*parts)[:-1] for v in p]), 16.0)


if __name__ == "__main__":
    unittest.main()
