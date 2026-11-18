"""Text measuring shared by the layout (shape sizes) and the scene (drawing)."""
from __future__ import annotations

import textwrap

from .model import CONDITION, END, LOOP, START

LINE_HEIGHT = 1.25  # multiple of font size
CHAR_WIDTH = 0.55  # approximate glyph width as a multiple of font size

# A literal "\n" typed into a name starts a new line in the diagram.
NEWLINE_MARK = "\\n"


def shape_kind(step_type: str) -> str:
    if step_type in (START, END):
        return "oval"
    if step_type == CONDITION:
        return "diamond"
    if step_type == LOOP:
        return "hexagon"
    return "rect"


HEXAGON_INSET = 0.12  # width of each pointed end of a loop hexagon, as a share of its width


def hexagon_points(cx: float, cy: float, w: float, h: float) -> list[tuple[float, float]]:
    """Corners of a loop step's hexagon (pointed left and right ends), clockwise from top left."""
    d = w * HEXAGON_INSET
    x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
    return [(x0 + d, y0), (x1 - d, y0), (x1, cy), (x1 - d, y1), (x0 + d, y1), (x0, cy)]


def split_name(text: str) -> list[str]:
    """Lines of a step name: real newlines and the two characters ``\\n`` both break."""
    return text.replace(NEWLINE_MARK, "\n").splitlines() or [""]


def wrap_text(text: str, max_width: float, size: int) -> list[str]:
    """Split at ``\\n`` marks, then wrap each line that is too wide."""
    max_chars = max(4, int(max_width / (size * CHAR_WIDTH)))
    lines: list[str] = []
    for paragraph in split_name(text):
        lines.extend(textwrap.wrap(paragraph, max_chars) or [""])
    return lines


def text_area_width(kind: str, w: float) -> float:
    """Width available for text inside a shape of width ``w``."""
    if kind == "oval":
        return w * 0.75
    if kind == "diamond":
        return w * 0.55
    if kind == "hexagon":
        return w * (1 - 2 * HEXAGON_INSET) - 8
    return w - 16


def needed_height(kind: str, line_count: int, size: int) -> float:
    """Smallest shape height that fits ``line_count`` lines of text."""
    text_h = line_count * size * LINE_HEIGHT
    if kind == "oval":
        return text_h / 0.7 + 6
    if kind == "diamond":
        return text_h / 0.5 + 10
    if kind == "hexagon":
        return text_h + 20
    return text_h + 16


def fitted_height(step_type: str, name: str, w: float, h: float, size: int) -> float:
    """``h`` grown, if necessary, so the wrapped ``name`` fits."""
    kind = shape_kind(step_type)
    lines = wrap_text(name, text_area_width(kind, w), size)
    return max(h, needed_height(kind, len(lines), size))
