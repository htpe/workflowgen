"""Diagram state: per-step positions and user adjustments on top of the table."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

from .layout import H_GAP, THREAD_GAP, V_GAP, auto_layout
from .model import (CONDITION, END, LOOP, SEQUENTIAL, START, Step, build_edges, display_text, edge_key,
                    parse_edge_key)
from .textfit import fitted_height

DEFAULT_SIZE = {START: (140, 50), END: (140, 50), SEQUENTIAL: (170, 60), CONDITION: (180, 90),
                LOOP: (180, 64)}
DEFAULT_FILL = {START: "#c8e6c9", END: "#ffcdd2", SEQUENTIAL: "#bbdefb", CONDITION: "#fff9c4",
                LOOP: "#ffe0b2"}
DEFAULT_OUTLINE = "#37474f"
DEFAULT_TEXT = "#000000"
DEFAULT_FONT_SIZE = 13
DEFAULT_EDGE_COLOR = "#455a64"
DEFAULT_BACKGROUND = "#ffffff"
DEFAULT_EDGE_LABEL_SIZE = 12
DEFAULT_LOOP_GAP = 30

# Layout directions: the flow runs down the page, or across it.
VERTICAL = "vertical"  # top to bottom; threads side by side
HORIZONTAL = "horizontal"  # left to right; threads one below the other
DIRECTIONS = (VERTICAL, HORIZONTAL)


@dataclass
class DiagramStyle:
    """Diagram-wide look. Per-shape/per-arrow overrides (NodeView/EdgeView) win over it."""

    background: str = DEFAULT_BACKGROUND
    font_size: int = DEFAULT_FONT_SIZE
    text_color: str = DEFAULT_TEXT
    edge_color: str = DEFAULT_EDGE_COLOR
    edge_label_size: int = DEFAULT_EDGE_LABEL_SIZE
    edge_label_color: str | None = None  # None = same colour as the arrow
    # Standard spacing used by the automatic layout (pixels at 100 %), whatever the layout direction.
    step_gap: int = V_GAP  # between steps along the flow
    branch_gap: int = H_GAP  # between shapes side by side (branches)
    thread_gap: int = THREAD_GAP  # between threads
    loop_gap: int = DEFAULT_LOOP_GAP  # how far loop-back arrows run from the shapes they pass
    fills: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_FILL))
    outlines: dict[str, str] = field(default_factory=lambda: {t: DEFAULT_OUTLINE for t in DEFAULT_FILL})
    font_sizes: dict[str, int] = field(default_factory=dict)  # per step type; missing = ``font_size``

    def font_size_for(self, step_type: str) -> int:
        return self.font_sizes.get(step_type) or self.font_size

    def fill_for(self, step_type: str) -> str:
        return self.fills.get(step_type) or DEFAULT_FILL.get(step_type, DEFAULT_FILL[SEQUENTIAL])

    def outline_for(self, step_type: str) -> str:
        return self.outlines.get(step_type) or DEFAULT_OUTLINE

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "DiagramStyle":
        style = _from_dict(cls, {k: v for k, v in data.items() if k not in ("fills", "outlines", "font_sizes")})
        style.fills.update({k: v for k, v in (data.get("fills") or {}).items() if v})
        style.outlines.update({k: v for k, v in (data.get("outlines") or {}).items() if v})
        style.font_sizes.update({k: int(v) for k, v in (data.get("font_sizes") or {}).items() if v})
        return style

    def copy(self) -> "DiagramStyle":
        return DiagramStyle.from_dict(self.to_dict())


DEFAULT_STYLE = DiagramStyle()  # never mutate


@dataclass
class NodeStyle:
    w: float
    h: float
    fill: str
    outline: str
    text_color: str
    font_size: int


@dataclass
class NodeView:
    """Position plus optional overrides; ``None`` means "use the type default"."""

    x: float = 0.0
    y: float = 0.0
    pinned: bool = False  # moved by the user, so auto-layout leaves it alone
    w: float | None = None
    h: float | None = None
    fill: str | None = None
    outline: str | None = None
    text_color: str | None = None
    font_size: int | None = None

    def style(self, step_type: str, name: str | None = None, defaults: DiagramStyle | None = None) -> NodeStyle:
        """Resolved style: this shape's overrides, else the diagram style ``defaults``.

        With ``name``, an automatic height grows to fit the text.
        """
        base = defaults or DEFAULT_STYLE
        dw, dh = DEFAULT_SIZE.get(step_type, DEFAULT_SIZE[SEQUENTIAL])
        w = self.w or dw
        font_size = self.font_size or base.font_size_for(step_type)
        h = self.h or dh
        if name is not None and not self.h:
            h = fitted_height(step_type, name, w, h, font_size)
        return NodeStyle(
            w=w,
            h=h,
            fill=self.fill or base.fill_for(step_type),
            outline=self.outline or base.outline_for(step_type),
            text_color=self.text_color or base.text_color,
            font_size=font_size,
        )

    def reset_style(self) -> None:
        self.w = self.h = self.fill = self.outline = self.text_color = self.font_size = None


@dataclass
class EdgeView:
    label: str | None = None  # None = default ("Yes"/"No"/none)
    color: str | None = None  # None = diagram style's arrow colour
    label_size: int | None = None  # None = diagram style's label size
    # Fine-tuned path: sideways shift of each segment of the automatic route, valid while that
    # route still has the same segment directions (``route``, e.g. "vhv"); see ``scene.apply_bends``.
    bends: list[float] = field(default_factory=list)
    route: str = ""
    label_dx: float = 0.0  # label moved by hand, relative to its automatic position
    label_dy: float = 0.0

    def is_default(self) -> bool:
        return (self.label is None and self.color is None and self.label_size is None
                and not self.has_adjusted_path())

    def has_adjusted_path(self) -> bool:
        return any(self.bends) or bool(self.label_dx or self.label_dy)

    def reset_path(self) -> None:
        self.bends, self.route, self.label_dx, self.label_dy = [], "", 0.0, 0.0


def _from_dict(cls, data: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in names})


class Diagram:
    def __init__(self) -> None:
        self.nodes: dict[str, NodeView] = {}
        self.edges: dict[str, EdgeView] = {}
        self.style = DiagramStyle()
        self.direction = VERTICAL

    @property
    def horizontal(self) -> bool:
        return self.direction == HORIZONTAL

    def node_style(self, view: NodeView, step: Step) -> NodeStyle:
        """Resolved style of a shape as drawn (overrides > diagram style > built-in defaults)."""
        return view.style(step.type, display_text(step), self.style)

    @classmethod
    def generate(cls, steps: list[Step], previous: "Diagram | None" = None) -> "Diagram":
        """Fresh auto-layout. Style adjustments from ``previous`` are kept."""
        diagram = cls()
        if previous:
            diagram.style = previous.style.copy()
            diagram.direction = previous.direction
            for sid, view in previous.nodes.items():
                kept = NodeView(**asdict(view))
                kept.pinned = False
                diagram.nodes[sid] = kept
            diagram.edges = {k: EdgeView(**asdict(v)) for k, v in previous.edges.items()}
            for view in diagram.edges.values():  # a fresh layout also means fresh arrow paths
                view.reset_path()
        diagram.sync(steps, relayout_all=True)
        return diagram

    def sync(self, steps: list[Step], relayout_all: bool = False) -> None:
        """Match the table: add/remove nodes and re-place every unpinned node."""
        types: dict[str, str] = {}
        names: dict[str, str] = {}
        for s in steps:
            if s.id and s.id not in types:
                types[s.id] = s.type
                names[s.id] = display_text(s)
        self.nodes = {k: v for k, v in self.nodes.items() if k in types}
        for sid in types:
            self.nodes.setdefault(sid, NodeView())

        valid_steps = [s for s in steps if s.id]
        edges = build_edges(valid_steps)
        sizes = {}
        for sid, t in types.items():
            st = self.nodes[sid].style(t, names[sid], self.style)
            sizes[sid] = (st.w, st.h)
        st = self.style
        gaps = {"step_gap": st.step_gap, "branch_gap": st.branch_gap, "thread_gap": st.thread_gap}
        if self.horizontal:
            # Lay out top to bottom with width and height swapped, then turn the result on its side.
            flipped = auto_layout(valid_steps, edges, {k: (h, w) for k, (w, h) in sizes.items()}, **gaps)
            positions = {k: (y, x) for k, (x, y) in flipped.items()}
        else:
            positions = auto_layout(valid_steps, edges, sizes, **gaps)
        for sid, view in self.nodes.items():
            if relayout_all or not view.pinned:
                view.x, view.y = positions[sid]
                view.pinned = False

        live = {e.key for e in edges}
        self.edges = {k: v for k, v in self.edges.items() if k in live and not v.is_default()}

    def edge_view(self, key: str) -> EdgeView:
        return self.edges.setdefault(key, EdgeView())

    def rename_node(self, old: str, new: str) -> None:
        if old in self.nodes:
            self.nodes[new] = self.nodes.pop(old)
        renamed = {}
        for key, view in self.edges.items():
            src, dst, kind = parse_edge_key(key)
            renamed[edge_key(new if src == old else src, new if dst == old else dst, kind)] = view
        self.edges = renamed

    def to_dict(self) -> dict:
        return {
            "nodes": {k: asdict(v) for k, v in self.nodes.items()},
            "edges": {k: asdict(v) for k, v in self.edges.items() if not v.is_default()},
            "style": self.style.to_dict(),
            "direction": self.direction,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Diagram":
        diagram = cls()
        diagram.nodes = {k: _from_dict(NodeView, v) for k, v in data.get("nodes", {}).items()}
        diagram.edges = {k: _from_dict(EdgeView, v) for k, v in data.get("edges", {}).items()}
        if isinstance(data.get("style"), dict):  # older files have no style: built-in defaults
            diagram.style = DiagramStyle.from_dict(data["style"])
        if data.get("direction") in DIRECTIONS:
            diagram.direction = data["direction"]
        return diagram
