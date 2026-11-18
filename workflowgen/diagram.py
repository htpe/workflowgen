"""Diagram state: per-step positions and user adjustments on top of the table."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

from .layout import auto_layout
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


@dataclass
class DiagramStyle:
    """Diagram-wide look. Per-shape/per-arrow overrides (NodeView/EdgeView) win over it."""

    background: str = DEFAULT_BACKGROUND
    font_size: int = DEFAULT_FONT_SIZE
    text_color: str = DEFAULT_TEXT
    edge_color: str = DEFAULT_EDGE_COLOR
    edge_label_size: int = DEFAULT_EDGE_LABEL_SIZE
    edge_label_color: str | None = None  # None = same colour as the arrow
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

    def is_default(self) -> bool:
        return self.label is None and self.color is None and self.label_size is None


def _from_dict(cls, data: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in data.items() if k in names})


class Diagram:
    def __init__(self) -> None:
        self.nodes: dict[str, NodeView] = {}
        self.edges: dict[str, EdgeView] = {}
        self.style = DiagramStyle()

    def node_style(self, view: NodeView, step: Step) -> NodeStyle:
        """Resolved style of a shape as drawn (overrides > diagram style > built-in defaults)."""
        return view.style(step.type, display_text(step), self.style)

    @classmethod
    def generate(cls, steps: list[Step], previous: "Diagram | None" = None) -> "Diagram":
        """Fresh auto-layout. Style adjustments from ``previous`` are kept."""
        diagram = cls()
        if previous:
            diagram.style = previous.style.copy()
            for sid, view in previous.nodes.items():
                kept = NodeView(**asdict(view))
                kept.pinned = False
                diagram.nodes[sid] = kept
            diagram.edges = {k: EdgeView(**asdict(v)) for k, v in previous.edges.items()}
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
        positions = auto_layout(valid_steps, edges, sizes)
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
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Diagram":
        diagram = cls()
        diagram.nodes = {k: _from_dict(NodeView, v) for k, v in data.get("nodes", {}).items()}
        diagram.edges = {k: _from_dict(EdgeView, v) for k, v in data.get("edges", {}).items()}
        if isinstance(data.get("style"), dict):  # older files have no style: built-in defaults
            diagram.style = DiagramStyle.from_dict(data["style"])
        return diagram
