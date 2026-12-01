"""Extract room outlines from Roborock map pixel data."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

_IMAGE_BLOCK_TYPE = 2
_MAP_INSIDE = 0xFF
_MAP_SCAN = 0x07
_CLOSING_RADIUS = 2
_SIMPLIFY_TOLERANCE = 4.0
_OUTLINE_MODE_PRECISE = "precise"
_OUTLINE_MODE_SQUARE = "square"

Point = tuple[int, int]
Edge = tuple[Point, Point]


def _uint16(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 2], "little")


def _uint32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "little")


def _room_number(pixel: int) -> int | None:
    if pixel in (_MAP_INSIDE, _MAP_SCAN) or pixel & 0x07 != 0x07:
        return None
    return pixel >> 3


def _image_block(raw: bytes) -> tuple[bytes, int, int, int, int] | None:
    if len(raw) < 4:
        return None

    block_start = _uint16(raw, 2)
    while block_start + 8 <= len(raw):
        block_header_length = _uint16(raw, block_start + 2)
        if block_header_length < 8 or block_start + block_header_length > len(raw):
            return None

        block_type = _uint16(raw, block_start)
        block_data_length = _uint32(raw, block_start + 4)
        block_data_start = block_start + block_header_length
        block_end = block_data_start + block_data_length
        if block_end > len(raw):
            return None

        if block_type == _IMAGE_BLOCK_TYPE:
            if block_header_length < 24:
                return None
            header = raw[block_start:block_data_start]
            top = _uint32(header, block_header_length - 16)
            left = _uint32(header, block_header_length - 12)
            height = _uint32(header, block_header_length - 8)
            width = _uint32(header, block_header_length - 4)
            if width == 0 or height == 0 or block_data_length < width * height:
                return None
            return (
                raw[block_data_start : block_data_start + width * height],
                width,
                height,
                top,
                left,
            )

        block_start = block_end

    return None


def _trace_loops(edges: Sequence[Edge]) -> list[list[Point]]:
    remaining = set(edges)
    outgoing: dict[Point, list[Point]] = defaultdict(list)
    for start, end in remaining:
        outgoing[start].append(end)

    loops: list[list[Point]] = []
    direction_order = {(1, 0): 0, (0, 1): 1, (-1, 0): 2, (0, -1): 3}

    while remaining:
        start, first_end = next(iter(remaining))
        loop = [start]
        previous_direction = (first_end[0] - start[0], first_end[1] - start[1])
        current = start

        while True:
            candidates = [end for end in outgoing[current] if (current, end) in remaining]
            if not candidates:
                break

            incoming = direction_order[previous_direction]

            def turn_rank(end: Point) -> int:
                direction = (end[0] - current[0], end[1] - current[1])
                turn = (direction_order[direction] - incoming) % 4
                return {1: 0, 0: 1, 3: 2, 2: 3}[turn]

            end = min(candidates, key=turn_rank)
            remaining.remove((current, end))
            previous_direction = (end[0] - current[0], end[1] - current[1])
            current = end
            loop.append(current)
            if current == start:
                loops.append(loop[:-1])
                break

    return loops


def _simplify_loop(loop: list[Point]) -> list[Point]:
    if len(loop) < 3:
        return loop

    simplified: list[Point] = []
    for index, point in enumerate(loop):
        previous = loop[index - 1]
        following = loop[(index + 1) % len(loop)]
        cross_product = (
            (point[0] - previous[0]) * (following[1] - point[1])
            - (point[1] - previous[1]) * (following[0] - point[0])
        )
        if cross_product != 0:
            simplified.append(point)
    return simplified


def _loop_area(loop: Sequence[Point]) -> int:
    return abs(
        sum(
            point[0] * loop[(index + 1) % len(loop)][1]
            - loop[(index + 1) % len(loop)][0] * point[1]
            for index, point in enumerate(loop)
        )
    )


def _close_mask(
    points: set[Point], width: int, height: int, radius: int
) -> set[Point]:
    """Close narrow exterior notches and holes in a binary room mask."""
    dilated: set[Point] = set()
    for x, y in points:
        for offset_y in range(-radius, radius + 1):
            next_y = y + offset_y
            if not 0 <= next_y < height:
                continue
            for offset_x in range(-radius, radius + 1):
                next_x = x + offset_x
                if 0 <= next_x < width:
                    dilated.add((next_x, next_y))

    closed: set[Point] = set()
    for x, y in dilated:
        if all(
            not (0 <= x + offset_x < width and 0 <= y + offset_y < height)
            or (x + offset_x, y + offset_y) in dilated
            for offset_y in range(-radius, radius + 1)
            for offset_x in range(-radius, radius + 1)
        ):
            closed.add((x, y))
    return closed


def _point_segment_distance(point: Point, start: Point, end: Point) -> float:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    if dx == 0 and dy == 0:
        return float((point[0] - start[0]) ** 2 + (point[1] - start[1]) ** 2) ** 0.5

    position = (
        (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    ) / (dx * dx + dy * dy)
    position = max(0.0, min(1.0, position))
    projected_x = start[0] + position * dx
    projected_y = start[1] + position * dy
    return float(
        (point[0] - projected_x) ** 2 + (point[1] - projected_y) ** 2
    ) ** 0.5


def _simplify_path(
    points: Sequence[Point], tolerance: float
) -> list[Point]:
    if len(points) <= 2:
        return list(points)

    distances = [
        _point_segment_distance(point, points[0], points[-1])
        for point in points[1:-1]
    ]
    maximum = max(distances, default=0.0)
    if maximum <= tolerance:
        return [points[0], points[-1]]

    split = distances.index(maximum) + 1
    left = _simplify_path(points[: split + 1], tolerance)
    right = _simplify_path(points[split:], tolerance)
    return left[:-1] + right


def _simplify_closed_loop(loop: list[Point], tolerance: float) -> list[Point]:
    if len(loop) <= 4:
        return loop

    start = min(range(len(loop)), key=lambda index: (loop[index][1], loop[index][0]))
    first = loop[start]
    opposite = max(
        range(len(loop)),
        key=lambda index: (
            (loop[index][0] - first[0]) ** 2
            + (loop[index][1] - first[1]) ** 2
        ),
    )
    forward = loop[start:] + loop[:start]
    opposite_offset = (opposite - start) % len(loop)
    first_half = forward[: opposite_offset + 1]
    second_half = forward[opposite_offset:] + [forward[0]]
    simplified = _simplify_path(first_half, tolerance)[:-1]
    simplified += _simplify_path(second_half, tolerance)[:-1]
    return simplified


def room_geometry(
    raw: bytes, mode: str = _OUTLINE_MODE_PRECISE
) -> dict[int, dict[str, Any]]:
    """Return the architectural outline or bounding box for each room."""
    if mode not in (_OUTLINE_MODE_PRECISE, _OUTLINE_MODE_SQUARE):
        mode = _OUTLINE_MODE_PRECISE
    image = _image_block(raw)
    if image is None:
        return {}

    data, width, height, top, left = image
    room_pixels: dict[int, set[Point]] = defaultdict(set)
    sums: dict[int, list[int]] = defaultdict(lambda: [0, 0, 0])

    for index, pixel in enumerate(data):
        room = _room_number(pixel)
        if room is None:
            continue

        x = index % width
        y = index // width
        room_pixels[room].add((x, y))
        sums[room][0] += x
        sums[room][1] += y
        sums[room][2] += 1

    if mode == _OUTLINE_MODE_SQUARE:
        geometry: dict[int, dict[str, Any]] = {}
        for room, pixels in room_pixels.items():
            min_x = min(x for x, _ in pixels)
            max_x = max(x for x, _ in pixels) + 1
            min_y = min(y for _, y in pixels)
            max_y = max(y for _, y in pixels) + 1
            geometry[room] = {
                "outline": [
                    [(min_x + left) * 50, (min_y + top) * 50],
                    [(max_x + left) * 50, (min_y + top) * 50],
                    [(max_x + left) * 50, (max_y + top) * 50],
                    [(min_x + left) * 50, (max_y + top) * 50],
                ]
            }
        return geometry

    edges_by_room: dict[int, list[Edge]] = defaultdict(list)
    for room, pixels in room_pixels.items():
        outline_pixels = _close_mask(pixels, width, height, _CLOSING_RADIUS)
        for x, y in outline_pixels:
            if (x, y - 1) not in outline_pixels:
                edges_by_room[room].append(((x, y), (x + 1, y)))
            if (x + 1, y) not in outline_pixels:
                edges_by_room[room].append(((x + 1, y), (x + 1, y + 1)))
            if (x, y + 1) not in outline_pixels:
                edges_by_room[room].append(((x + 1, y + 1), (x, y + 1)))
            if (x - 1, y) not in outline_pixels:
                edges_by_room[room].append(((x, y + 1), (x, y)))

    label_points: dict[int, tuple[float, float, float]] = {}
    for index, pixel in enumerate(data):
        room = _room_number(pixel)
        if room is None:
            continue
        x = index % width + 0.5
        y = index // width + 0.5
        mean_x = sums[room][0] / sums[room][2] + 0.5
        mean_y = sums[room][1] / sums[room][2] + 0.5
        distance = (x - mean_x) ** 2 + (y - mean_y) ** 2
        if room not in label_points or distance < label_points[room][2]:
            label_points[room] = (x, y, distance)

    geometry: dict[int, dict[str, Any]] = {}
    for room, edges in edges_by_room.items():
        loops = [_simplify_loop(loop) for loop in _trace_loops(edges)]
        loops = [loop for loop in loops if len(loop) >= 3]
        if not loops:
            continue

        outline = _simplify_closed_loop(
            max(loops, key=_loop_area), _SIMPLIFY_TOLERANCE
        )
        label_x, label_y, _ = label_points[room]
        geometry[room] = {
            "outline": [
                [(x + left) * 50, (y + top) * 50] for x, y in outline
            ],
            "x": round((label_x + left) * 50),
            "y": round((label_y + top) * 50),
        }

    return geometry
