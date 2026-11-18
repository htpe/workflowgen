"""Backend-neutral drawing primitives.

``build_scene`` turns steps + diagram into shapes, lines and text. The Tk
canvas, PNG and EPS renderers all draw the same scene, so exports match the
screen.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import SimpleNamespace

from .diagram import Diagram
from .model import Step, build_edges, default_edge_label, display_text
from .textfit import (CHAR_WIDTH, LINE_HEIGHT, hexagon_points, shape_kind, text_area_width,  # noqa: F401
                      wrap_text)

Point = tuple[float, float]
Owner = tuple[str, str]  # ("node", step id) or ("edge", edge key)

ARROW_LENGTH = 10.0
ARROW_HALF_WIDTH = 5.0
EDGE_WIDTH = 1.5
NODE_LINE_WIDTH = 2.0



@dataclass
class ShapeItem:
    kind: str  # "oval" (points = bbox corners) or "polygon"
    points: list[Point]
    fill: str
    outline: str
    width: float
    owner: Owner


@dataclass
class LineItem:
    points: list[Point]
    color: str
    width: float
    owner: Owner
    arrow: bool = True
    route: str = ""  # segment directions of the automatic route ("h"/"v"; "" = can't be fine-tuned)
    handles: list = field(default_factory=list)  # [(segment index, x, y, "h" or "v")] to drag segments


@dataclass
class TextItem:
    x: float
    y: float
    lines: list[str]
    color: str
    size: int
    owner: Owner
    anchor: str = "center"  # "center" or "w" (left edge, vertically centred)
    is_label: bool = False  # an arrow's label (can be dragged)


@dataclass
class Scene:
    items: list = field(default_factory=list)
    background: str = "#ffffff"  # diagram background colour (exports may replace it with transparency)

    def bounds(self) -> tuple[float, float, float, float]:
        xs: list[float] = []
        ys: list[float] = []
        for item in self.items:
            if isinstance(item, TextItem):
                width = max((len(line) for line in item.lines), default=0) * item.size * CHAR_WIDTH
                height = len(item.lines) * item.size * LINE_HEIGHT
                left = item.x if item.anchor == "w" else item.x - width / 2
                xs += [left, left + width]
                ys += [item.y - height / 2, item.y + height / 2]
            else:
                pad = getattr(item, "width", 0) / 2 + (ARROW_HALF_WIDTH if isinstance(item, LineItem) else 0)
                for px, py in item.points:
                    xs += [px - pad, px + pad]
                    ys += [py - pad, py + pad]
        if not xs:
            return (0.0, 0.0, 0.0, 0.0)
        return (min(xs), min(ys), max(xs), max(ys))


def boundary_point(kind: str, cx: float, cy: float, w: float, h: float, tx: float, ty: float) -> Point:
    """Where the ray from the shape centre towards (tx, ty) leaves the shape."""
    dx, dy = tx - cx, ty - cy
    if dx == 0 and dy == 0:
        return cx, cy
    a, b = w / 2, h / 2
    if kind == "oval":
        t = 1 / math.sqrt((dx / a) ** 2 + (dy / b) ** 2)
    elif kind == "diamond":
        t = 1 / (abs(dx) / a + abs(dy) / b)
    elif kind == "hexagon":
        return _ray_exit(hexagon_points(cx, cy, w, h), cx, cy, dx, dy)
    elif kind == "vhexagon":  # a hexagon seen with x and y swapped (horizontal layouts route that way)
        return _ray_exit([(py, px) for px, py in hexagon_points(cy, cx, h, w)], cx, cy, dx, dy)
    else:
        t = min(a / abs(dx) if dx else math.inf, b / abs(dy) if dy else math.inf)
    return cx + dx * t, cy + dy * t




def _ray_exit(polygon: list[Point], cx: float, cy: float, dx: float, dy: float) -> Point:
    """Where the ray from (cx, cy) along (dx, dy) leaves a convex polygon around that point."""
    best = math.inf
    for (px, py), (qx, qy) in zip(polygon, polygon[1:] + polygon[:1]):
        ex, ey = qx - px, qy - py
        denom = dx * ey - dy * ex
        if abs(denom) < 1e-12:
            continue
        t = ((px - cx) * ey - (py - cy) * ex) / denom  # along the ray
        u = ((px - cx) * dy - (py - cy) * dx) / denom  # along the polygon side
        if t > 0 and -1e-9 <= u <= 1 + 1e-9:
            best = min(best, t)
    if best == math.inf:
        return cx, cy
    return cx + dx * best, cy + dy * best


def arrow_head(p0: Point, p1: Point) -> tuple[Point, list[Point]]:
    """Return (base point where the line should stop, triangle points)."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    length = math.hypot(dx, dy) or 1.0
    ux, uy = dx / length, dy / length
    bx, by = p1[0] - ux * ARROW_LENGTH, p1[1] - uy * ARROW_LENGTH
    px, py = -uy * ARROW_HALF_WIDTH, ux * ARROW_HALF_WIDTH
    return (bx, by), [p1, (bx + px, by + py), (bx - px, by - py)]


Box = tuple[float, float, float, float]  # x0, y0, x1, y1
LOOP_GAP = 30.0  # distance of a loop detour from the shapes it passes
CLEARANCE = 8.0  # minimum distance kept between a detour and other shapes


def _segment_hits(p: Point, q: Point, box: Box) -> bool:
    """Does the axis-aligned segment p-q come within CLEARANCE of ``box``?"""
    x0, y0, x1, y1 = box[0] - CLEARANCE, box[1] - CLEARANCE, box[2] + CLEARANCE, box[3] + CLEARANCE
    return max(p[0], q[0]) >= x0 and min(p[0], q[0]) <= x1 and max(p[1], q[1]) >= y0 and min(p[1], q[1]) <= y1


def _runs_along(p: Point, q: Point, s1: Point, s2: Point, tol: float = 6.0) -> bool:
    """Do two axis-aligned segments run on top of each other (parallel and overlapping)?

    Perpendicular crossings are fine; this only catches arrows sharing a line.
    """
    if abs(p[1] - q[1]) < 0.5 and abs(s1[1] - s2[1]) < 0.5:  # both horizontal
        return abs(p[1] - s1[1]) < tol and min(max(p[0], q[0]), max(s1[0], s2[0])) - \
            max(min(p[0], q[0]), min(s1[0], s2[0])) > tol
    if abs(p[0] - q[0]) < 0.5 and abs(s1[0] - s2[0]) < 0.5:  # both vertical
        return abs(p[0] - s1[0]) < tol and min(max(p[1], q[1]), max(s1[1], s2[1])) - \
            max(min(p[1], q[1]), min(s1[1], s2[1])) > tol
    return False


def _is_loop(a, sa, b, sb) -> bool:
    return b.y + sb.h / 2 <= a.y - sa.h / 2


def _loop_route(a, sa, b, sb, obstacles: list[Box],
                lines: list[tuple[Point, Point]] | None = None, gap: float = LOOP_GAP) -> list[Point]:
    """Route a loop-back edge (target above source) round whichever side is clear.

    Candidates are tried nearest first: just right of both shapes, just left of
    them, then beyond each obstacle on either side; entering the target from
    the side, then from above. A route must not touch other shapes; ideally it
    also doesn't run along an already-routed arrow (``lines``). Falls back to
    the right side.
    """
    right = max(a.x + sa.w / 2, b.x + sb.w / 2)
    left = min(a.x - sa.w / 2, b.x - sb.w / 2)
    top_y = b.y - sb.h / 2 - 18  # join just above the target (merges with its incoming arrow)
    band = [o for o in obstacles if o[3] >= top_y - CLEARANCE and o[1] <= a.y + CLEARANCE]

    def side_entry(x: float) -> list[Point]:
        sx = a.x + sa.w / 2 if x > a.x else a.x - sa.w / 2
        ex = b.x + sb.w / 2 if x > b.x else b.x - sb.w / 2
        return [(sx, a.y), (x, a.y), (x, b.y), (ex, b.y)]

    def top_entry(x: float) -> list[Point]:
        sx = a.x + sa.w / 2 if x > a.x else a.x - sa.w / 2
        return [(sx, a.y), (x, a.y), (x, top_y), (b.x, top_y), (b.x, b.y - sb.h / 2)]

    candidates = [right + gap, left - gap]
    candidates += [o[2] + gap for o in band if o[2] > right]
    candidates += [o[0] - gap for o in band if o[0] < left]
    centre = (left + right) / 2
    ordered = sorted(candidates, key=lambda c: abs(c - centre))
    lines = lines or []

    def clear(pts: list[Point], check_lines: bool) -> bool:
        segments = list(zip(pts, pts[1:]))
        if any(_segment_hits(p, q, o) for p, q in segments for o in band):
            return False
        return not check_lines or not any(_runs_along(p, q, s1, s2) for p, q in segments for s1, s2 in lines)

    for check_lines in (True, False):
        for shape in (side_entry, top_entry):
            for x in ordered:
                pts = shape(x)
                if clear(pts, check_lines):
                    return pts
    return side_entry(right + gap)


BEND_STUB = 15.0  # length of the piece kept at a shape when an arrow's end segment is shifted sideways


def route_signature(points: list[Point]) -> str:
    """Directions of the segments ("h"/"v"), or "" if a segment is diagonal or two in a row run the same way."""
    sig = ""
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if abs(y1 - y0) < 0.5:
            d = "h"
        elif abs(x1 - x0) < 0.5:
            d = "v"
        else:
            return ""
        if sig and sig[-1] == d and len(points) > 2:
            return ""
        sig += d
    return sig


def apply_bends(points: list[Point], bends: list[float]) -> tuple[list[Point], list[tuple[int, float, float, str]]]:
    """Shift each segment sideways by ``bends[i]`` (y for "h" segments, x for "v").

    Corners move so that the path stays orthogonal; the end points stay on
    their shapes, so a shifted first/last segment gets a short jog
    (``BEND_STUB``) next to its shape. Returns the new points and a drag
    handle (segment index, x, y, direction) at the middle of each segment.
    """
    sig = route_signature(points)
    if not sig:
        return points, []
    n = len(sig)
    offsets = [(bends[i] if i < len(bends) else 0.0) for i in range(n)]
    # The line each segment lies on after the shift.
    lines = [points[i][1] + offsets[i] if d == "h" else points[i][0] + offsets[i] for i, d in enumerate(sig)]

    def corner(k: int) -> Point:  # between segment k-1 and k
        if sig[k - 1] == "h":
            return (lines[k], lines[k - 1])
        return (lines[k - 1], lines[k])

    def stub(p: Point, q: Point) -> Point:  # point on p->q, a little away from p
        length = math.hypot(q[0] - p[0], q[1] - p[1]) or 1.0
        t = min(BEND_STUB, length / 3) / length
        return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)

    def shifted(p: Point, i: int) -> Point:
        return (p[0], lines[i]) if sig[i] == "h" else (lines[i], p[1])

    # Each segment i is rebuilt from where it starts to where it ends on its shifted line.
    out: list[Point] = [points[0]]
    handles = []
    for i in range(n):
        if i == 0 and offsets[0]:
            s = stub(points[0], points[1])
            out += [s, shifted(s, 0)]
        start = out[-1]
        if i == n - 1:
            end_point = points[-1]
            if offsets[i]:
                s = stub(points[-1], points[-2])
                seg_end = shifted(s, i)
                out += [seg_end, s, end_point]
            else:
                seg_end = end_point
                out.append(end_point)
        else:
            seg_end = corner(i + 1)
            out.append(seg_end)
        handles.append((i, (start[0] + seg_end[0]) / 2, (start[1] + seg_end[1]) / 2, sig[i]))
    return out, handles


def _route(kind_a, a, sa, kind_b, b, sb, edge_kind: str) -> list[Point]:
    """Route a non-loop edge (``build_scene`` sends loop-backs to ``_loop_route``)."""
    ax, ay, bx, by = a.x, a.y, b.x, b.y
    a_bottom, b_top = ay + sa.h / 2, by - sb.h / 2
    if b_top >= a_bottom - 1:  # target below: orthogonal elbow
        end = (bx, b_top)
        if edge_kind in ("no", "out") and abs(bx - ax) > sa.w / 4:
            side = 1 if bx > ax else -1
            start = (ax + side * sa.w / 2, ay)
            return [start, (bx, ay), end]
        start = (ax, a_bottom)
        if abs(bx - ax) < 1:
            return [start, end]
        mid_y = max(start[1] + 10, end[1] - 25) if end[1] - start[1] > 35 else (start[1] + end[1]) / 2
        return [start, (ax, mid_y), (bx, mid_y), end]
    if _is_loop(a, sa, b, sb):  # only reached when called directly
        return _loop_route(a, sa, b, sb, [])
    # Side by side: straight line between the outlines.
    return [
        boundary_point(kind_a, ax, ay, sa.w, sa.h, bx, by),
        boundary_point(kind_b, bx, by, sb.w, sb.h, ax, ay),
    ]


def build_scene(steps: list[Step], diagram: Diagram) -> Scene:
    scene = Scene(background=diagram.style.background)
    by_id: dict[str, Step] = {}
    for s in steps:
        if s.id and s.id in diagram.nodes:
            by_id.setdefault(s.id, s)
    styles = {sid: diagram.node_style(diagram.nodes[sid], s) for sid, s in by_id.items()}

    boxes: dict[str, Box] = {}
    for sid, st in styles.items():
        v = diagram.nodes[sid]
        boxes[sid] = (v.x - st.w / 2, v.y - st.h / 2, v.x + st.w / 2, v.y + st.h / 2)

    # Routing works top to bottom. A horizontal (left-to-right) diagram is routed
    # with x and y swapped (and width and height), and the points swapped back.
    flip = diagram.horizontal
    if flip:
        pos = {sid: SimpleNamespace(x=v.y, y=v.x) for sid, v in diagram.nodes.items() if sid in styles}
        dims = {sid: SimpleNamespace(w=st.h, h=st.w) for sid, st in styles.items()}
        route_boxes = {sid: (b[1], b[0], b[3], b[2]) for sid, b in boxes.items()}
    else:
        pos, dims, route_boxes = diagram.nodes, styles, boxes

    def route_kind(sid: str) -> str:
        kind = shape_kind(by_id[sid].type)
        return "vhexagon" if flip and kind == "hexagon" else kind

    # Route ordinary edges first, then loop-backs, so loops can avoid running
    # along arrows that are already placed.
    edges = build_edges(list(by_id.values()))
    routes: dict[str, list[Point]] = {}
    loops = []
    for edge in edges:
        a, b = pos[edge.src], pos[edge.dst]
        sa, sb = dims[edge.src], dims[edge.dst]
        if _is_loop(a, sa, b, sb):
            loops.append(edge)
        else:
            routes[edge.key] = _route(route_kind(edge.src), a, sa, route_kind(edge.dst), b, sb, edge.kind)
    placed = [seg for pts in routes.values() for seg in zip(pts, pts[1:])]
    for edge in loops:
        others = [box for sid, box in route_boxes.items() if sid not in (edge.src, edge.dst)]
        pts = _loop_route(pos[edge.src], dims[edge.src], pos[edge.dst], dims[edge.dst], others, placed,
                          gap=diagram.style.loop_gap)
        routes[edge.key] = pts
        placed.extend(zip(pts, pts[1:]))
    if flip:
        routes = {key: [(y, x) for x, y in pts] for key, pts in routes.items()}

    labels: list[TextItem] = []
    ds = diagram.style
    for edge in edges:
        points = routes[edge.key]
        view = diagram.edges.get(edge.key)
        own_color = view.color if view and view.color else None
        color = own_color or ds.edge_color
        owner = ("edge", edge.key)
        sig = route_signature(points)
        if view and view.bends and view.route == sig:
            points, handles = apply_bends(points, view.bends)
        else:
            handles = apply_bends(points, [])[1]
        scene.items.append(LineItem(points, color, EDGE_WIDTH, owner, route=sig, handles=handles))
        label = view.label if view and view.label is not None else default_edge_label(edge.kind, by_id[edge.src])
        if label:
            # An arrow's own colour also colours its label; otherwise the style's label colour.
            label_color = own_color or ds.edge_label_color or color
            size = (view.label_size if view and view.label_size else None) or ds.edge_label_size
            lines = wrap_text(label, 10_000, size)  # "\n" works in labels too
            (x0, y0), (x1, y1) = points[0], points[1]
            if abs(x1 - x0) >= abs(y1 - y0):  # horizontal first segment: label above it, next to the source
                # (at the segment's middle it could sit on top of another arrow crossing there and look
                # like that arrow's label)
                half = len(lines) * size * LINE_HEIGHT / 2
                text_w = max(len(line) for line in lines) * size * CHAR_WIDTH
                seg = abs(x1 - x0)
                direction = 1 if x1 >= x0 else -1
                offset = text_w / 2 + 8 if seg >= text_w + 16 else seg / 2
                pos = (x0 + direction * offset, y0 - 4 - half)
                anchor = "center"
            else:  # vertical: label to the right, near the start (above it when the arrow goes up)
                direction = 1 if y1 >= y0 else -1
                pos = (x0 + 6, y0 + direction * min(4 + len(lines) * size * LINE_HEIGHT / 2, abs(y1 - y0) / 2))
                anchor = "w"
            dx, dy = (view.label_dx, view.label_dy) if view else (0.0, 0.0)
            labels.append(TextItem(pos[0] + dx, pos[1] + dy, lines, label_color, size, owner, anchor, is_label=True))
    scene.items.extend(labels)

    for sid, step in by_id.items():
        view, st = diagram.nodes[sid], styles[sid]
        kind = shape_kind(step.type)
        owner = ("node", sid)
        x0, y0, x1, y1 = view.x - st.w / 2, view.y - st.h / 2, view.x + st.w / 2, view.y + st.h / 2
        if kind == "oval":
            scene.items.append(ShapeItem("oval", [(x0, y0), (x1, y1)], st.fill, st.outline, NODE_LINE_WIDTH, owner))
        elif kind == "diamond":
            pts = [(view.x, y0), (x1, view.y), (view.x, y1), (x0, view.y)]
            scene.items.append(ShapeItem("polygon", pts, st.fill, st.outline, NODE_LINE_WIDTH, owner))
        elif kind == "hexagon":
            pts = hexagon_points(view.x, view.y, st.w, st.h)
            scene.items.append(ShapeItem("polygon", pts, st.fill, st.outline, NODE_LINE_WIDTH, owner))
        else:
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            scene.items.append(ShapeItem("polygon", pts, st.fill, st.outline, NODE_LINE_WIDTH, owner))
        lines = wrap_text(display_text(step), text_area_width(kind, st.w), st.font_size)
        scene.items.append(TextItem(view.x, view.y, lines, st.text_color, st.font_size, owner))
    return scene
