"""Tests for Roborock room outline extraction."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

_MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "roborock_custom_map"
    / "room_geometry.py"
)
_SPEC = importlib.util.spec_from_file_location("room_geometry", _MODULE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
room_geometry = _MODULE.room_geometry


def _raw_map(
    rows: list[list[int]], *, left: int = 10, top: int = 20
) -> bytes:
    width = len(rows[0])
    height = len(rows)
    map_header = bytearray(20)
    map_header[2:4] = (20).to_bytes(2, "little")

    image_header = bytearray(24)
    image_header[0:2] = (2).to_bytes(2, "little")
    image_header[2:4] = (24).to_bytes(2, "little")
    image_header[4:8] = (width * height).to_bytes(4, "little")
    image_header[8:12] = top.to_bytes(4, "little")
    image_header[12:16] = left.to_bytes(4, "little")
    image_header[16:20] = height.to_bytes(4, "little")
    image_header[20:24] = width.to_bytes(4, "little")

    return bytes(map_header + image_header + bytes(sum(rows, [])))


class RoomGeometryTests(unittest.TestCase):
    """Verify room pixel boundaries become card-compatible outlines."""

    def test_extracts_rectangle_outline(self) -> None:
        geometry = room_geometry(_raw_map([[15, 15], [15, 15]]))[1]

        self.assertEqual(
            sorted(geometry["outline"]),
            [[500, 1000], [500, 1100], [600, 1000], [600, 1100]],
        )
        self.assertEqual(geometry["x"], 525)
        self.assertEqual(geometry["y"], 1025)

    def test_extracts_concave_outline_without_collinear_points(self) -> None:
        rows = [[15] * 20 for _ in range(5)]
        rows.extend([[0] * 15 + [15] * 5 for _ in range(15)])
        precise_geometry = room_geometry(_raw_map(rows), "precise")[1]
        square_geometry = room_geometry(_raw_map(rows), "square")[1]

        self.assertLessEqual(len(precise_geometry["outline"]), 8)
        self.assertIn([500, 1000], precise_geometry["outline"])
        self.assertIn([1500, 2000], precise_geometry["outline"])
        self.assertIn([1250, 1250], precise_geometry["outline"])
        self.assertEqual(len(square_geometry["outline"]), 4)
        self.assertGreater(
            len(precise_geometry["outline"]), len(square_geometry["outline"])
        )

    def test_keeps_diagonally_touching_components_separate(self) -> None:
        rows = [[15] * 12 + [0] * 18]
        rows += [[15] * 12 + [0] * 18 for _ in range(11)]
        rows += [[0] * 30 for _ in range(10)]
        rows += [[0] * 22 + [15] * 8 for _ in range(8)]
        geometry = room_geometry(_raw_map(rows))[1]

        self.assertLessEqual(len(geometry["outline"]), 4)
        self.assertEqual(max(point[0] for point in geometry["outline"]), 1100)
        self.assertEqual(max(point[1] for point in geometry["outline"]), 1600)

    def test_simplifies_furniture_sized_edge_noise(self) -> None:
        rows = [[0] * 30 for _ in range(30)]
        for y in range(5, 25):
            for x in range(5, 25):
                rows[y][x] = 15
        rows[5][10] = 0
        rows[5][11] = 0
        rows[6][10] = 0
        rows[12][5] = 0
        rows[13][5] = 0
        rows[13][6] = 0

        precise_geometry = room_geometry(_raw_map(rows), "precise")[1]
        square_geometry = room_geometry(_raw_map(rows), "square")[1]

        self.assertLessEqual(len(precise_geometry["outline"]), 8)
        self.assertEqual(len(square_geometry["outline"]), 4)

    def test_ignores_non_room_pixels_and_malformed_input(self) -> None:
        self.assertEqual(room_geometry(_raw_map([[255, 7, 0, 1]])), {})
        self.assertEqual(room_geometry(b"not a roborock map"), {})


if __name__ == "__main__":
    unittest.main()
