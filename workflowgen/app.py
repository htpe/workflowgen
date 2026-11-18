"""Tkinter GUI: step table on the left, interactive workflow diagram on the right."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

from . import export, storage
from .diagram import HORIZONTAL, VERTICAL, Diagram, DiagramStyle, NodeView
from .history import History
from .model import (CONDITION, END, FIELDS, LOOP, NO_TARGET, SEQUENTIAL, START, STEP_TYPES, TARGET_FIELDS, Step,
                    add_connection,
                    build_edges, default_edge_label, edge_key, freeze_implicit, id_prefix, last_in_thread, main_thread,
                    new_thread_prefix, parse_edge_key, remove_connection, rename_step, sample_steps, step_threads,
                    thread_label, unique_id, validate)
from .scene import ARROW_HALF_WIDTH, ARROW_LENGTH, LINE_HEIGHT, LineItem, ShapeItem, TextItem, build_scene

HEADINGS = {"id": "ID", "type": "Type", "name": "Name", "next": "Next →", "yes": "Yes →", "no": "No →",
            "align": "Align ↔", "tries": "Tries", "out": "Out of tries →"}
COL_WIDTHS = {"id": 50, "type": 85, "name": 160, "next": 55, "yes": 55, "no": 55, "align": 60, "tries": 45, "out": 90}
# What the connection columns mean on a loop row (shown in the status bar while editing them).
LOOP_HINTS = {
    "name": "Loop: the name is the condition checked after each try, e.g. 'Payment accepted?'.",
    "next": "Loop: Next is not used by loops (Yes = go on, No = retry, Out of tries = exception).",
    "yes": "Loop: Yes = condition met, the next step (blank = the row below in this thread).",
    "no": "Loop: No = condition not met, the step to retry (blank = the row above in this thread).",
    "out": "Loop: Out of tries = the exception path when all tries are used up (needs Tries).",
    "tries": "Loop: maximum number of tries (blank = repeat until the condition is met).",
}
SELECT_COLOR = "#1e88e5"
TABLE_TYPES = [("Workflow table (JSON, keeps diagram adjustments)", "*.json"), ("CSV table", "*.csv")]
OPEN_TYPES = [("Workflow tables", "*.json *.csv"), ("JSON", "*.json"), ("CSV", "*.csv"), ("All files", "*.*")]
EXPORT_NAMES = {"png": "PNG image", "svg": "SVG vector image", "pdf": "PDF document", "eps": "EPS (PostScript)"}
THREAD_TINTS = ("#eef6ff", "#fff4e5", "#f1f8e9", "#fce4ec", "#ede7f6", "#e0f7fa")  # table row tints per thread
MIN_ZOOM, MAX_ZOOM = 0.25, 4.0
SCROLL_MARGIN = 60  # extra scroll space around the drawing, in screen pixels
HANDLE_RADIUS = 6
# Spacing settings in the style dialog: (DiagramStyle attribute, label, min, max).
GAP_FIELDS = (
    ("step_gap", "Between steps (along the flow)", 10, 400),
    ("branch_gap", "Between shapes side by side (branches)", 10, 400),
    ("thread_gap", "Between threads", 20, 600),
    ("loop_gap", "Loop-back arrows, distance from shapes", 10, 200),
)
BEND_HANDLE = 4  # half size of the square segment handles on a selected arrow (screen pixels)
BEND_SNAP = 4  # a segment dragged back within this distance of its automatic place snaps back


def _is_text_widget(widget) -> bool:
    return isinstance(widget, (tk.Entry, ttk.Entry, tk.Text))


class PngOptionsDialog(simpledialog.Dialog):
    """Ask for PNG scale and background; ``result`` = (scale, transparent) or None."""

    def __init__(self, parent, scene, scale: int, transparent: bool) -> None:
        self.scene = scene
        self.scale_var = tk.StringVar(value=f"{scale}×")
        self.transparent_var = tk.BooleanVar(value=transparent)
        super().__init__(parent, "PNG export options")

    def body(self, master):
        ttk.Label(master, text="Scale").grid(row=0, column=0, sticky="w", padx=(0, 8))
        combo = ttk.Combobox(master, textvariable=self.scale_var, values=["1×", "2×", "3×", "4×"],
                             state="readonly", width=6)
        combo.grid(row=0, column=1, sticky="w")
        self.info = ttk.Label(master, foreground="#555")
        self.info.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 8))
        ttk.Checkbutton(master, text="Transparent background", variable=self.transparent_var).grid(
            row=2, column=0, columnspan=2, sticky="w")
        combo.bind("<<ComboboxSelected>>", lambda e: self._update_info())
        self._update_info()
        return combo

    def _scale(self) -> int:
        return int(self.scale_var.get().rstrip("×"))

    def _update_info(self) -> None:
        w, h = export.png_size(self.scene, self._scale())
        self.info.configure(text=f"{w} × {h} pixels, {72 * self._scale()} dpi")

    def apply(self) -> None:
        self.result = (self._scale(), self.transparent_var.get())


class StyleDialog(simpledialog.Dialog):
    """Edit the diagram-wide style. ``result`` = new DiagramStyle (OK) or None (Cancel).

    ``on_apply(style)`` is called by the Apply button so changes can be previewed.
    """

    def __init__(self, parent, style: DiagramStyle, on_apply) -> None:
        self.style = style.copy()
        self.on_apply = on_apply
        self._swatches: list[tuple[tk.Label, callable]] = []
        self.font_var = tk.StringVar(value=str(self.style.font_size))
        self.label_size_var = tk.StringVar(value=str(self.style.edge_label_size))
        self.same_label_var = tk.BooleanVar(value=self.style.edge_label_color is None)
        self.type_font_vars = {t: tk.StringVar(value=str(self.style.font_sizes.get(t, ""))) for t in STEP_TYPES}
        self.gap_vars = {attr: tk.StringVar(value=str(getattr(self.style, attr))) for attr, *_ in GAP_FIELDS}
        super().__init__(parent, "Diagram style")

    # --- widgets
    def _color_cell(self, parent, row: int, column: int, getter, setter, text: str = "Change…") -> None:
        cell = ttk.Frame(parent)
        cell.grid(row=row, column=column, sticky="w", padx=(0, 10), pady=2)
        swatch = tk.Label(cell, width=3, relief=tk.SOLID, borderwidth=1, background=getter())
        swatch.pack(side=tk.LEFT)

        def pick():
            color = colorchooser.askcolor(color=getter(), parent=self)[1]
            if color:
                setter(color)
                self._refresh()

        ttk.Button(cell, text=text, command=pick).pack(side=tk.LEFT, padx=(3, 0))
        self._swatches.append((swatch, getter))

    def body(self, master):
        s = self
        general = ttk.LabelFrame(master, text="Diagram", padding=6)
        general.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(general, text="Background").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._color_cell(general, 0, 1, lambda: s.style.background, lambda c: setattr(s.style, "background", c))

        shapes = ttk.LabelFrame(master, text="Shapes (used unless a shape has its own setting)", padding=6)
        shapes.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        ttk.Label(shapes, text="Font size").grid(row=0, column=0, sticky="w", padx=(0, 8))
        first = ttk.Spinbox(shapes, from_=6, to=48, textvariable=self.font_var, width=5)
        first.grid(row=0, column=1, sticky="w")
        ttk.Label(shapes, text="Text colour").grid(row=0, column=2, sticky="w", padx=(12, 8))
        self._color_cell(shapes, 0, 3, lambda: s.style.text_color, lambda c: setattr(s.style, "text_color", c))
        ttk.Label(shapes, text="Fill", foreground="#555").grid(row=1, column=1, sticky="w", pady=(8, 0))
        ttk.Label(shapes, text="Outline", foreground="#555").grid(row=1, column=3, sticky="w", pady=(8, 0))
        ttk.Label(shapes, text="Font size", foreground="#555").grid(row=1, column=4, sticky="w", pady=(8, 0))
        sizes = ("",) + tuple(str(n) for n in range(6, 49))  # blank = general font size
        for i, step_type in enumerate(STEP_TYPES, start=2):
            ttk.Label(shapes, text=step_type).grid(row=i, column=0, sticky="w")
            self._color_cell(shapes, i, 1, lambda t=step_type: s.style.fill_for(t),
                             lambda c, t=step_type: s.style.fills.__setitem__(t, c))
            self._color_cell(shapes, i, 3, lambda t=step_type: s.style.outline_for(t),
                             lambda c, t=step_type: s.style.outlines.__setitem__(t, c))
            ttk.Spinbox(shapes, values=sizes, textvariable=self.type_font_vars[step_type], width=5,
                        wrap=False).grid(row=i, column=4, sticky="w")
        ttk.Label(shapes, foreground="#555", text="Blank font size = the general font size above.").grid(
            row=len(STEP_TYPES) + 2, column=0, columnspan=5, sticky="w", pady=(4, 0))

        arrows = ttk.LabelFrame(master, text="Arrows (used unless an arrow has its own setting)", padding=6)
        arrows.grid(row=2, column=0, sticky="ew")
        ttk.Label(arrows, text="Colour").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self._color_cell(arrows, 0, 1, lambda: s.style.edge_color, lambda c: setattr(s.style, "edge_color", c))
        ttk.Label(arrows, text="Label size").grid(row=1, column=0, sticky="w", padx=(0, 8))
        ttk.Spinbox(arrows, from_=6, to=48, textvariable=self.label_size_var, width=5).grid(row=1, column=1,
                                                                                           sticky="w")
        ttk.Label(arrows, text="Label colour").grid(row=2, column=0, sticky="w", padx=(0, 8))

        def set_label_color(c):
            s.style.edge_label_color = c
            s.same_label_var.set(False)

        self._color_cell(arrows, 2, 1, lambda: s.style.edge_label_color or s.style.edge_color, set_label_color)
        ttk.Checkbutton(arrows, text="same as arrow", variable=self.same_label_var,
                        command=self._refresh).grid(row=2, column=2, sticky="w")

        spacing = ttk.LabelFrame(master, text="Spacing (automatic layout, pixels at 100 %)", padding=6)
        spacing.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        for row, (attr, text, lo, hi) in enumerate(GAP_FIELDS):
            ttk.Label(spacing, text=text).grid(row=row, column=0, sticky="w", padx=(0, 8))
            ttk.Spinbox(spacing, from_=lo, to=hi, increment=5, textvariable=self.gap_vars[attr], width=5).grid(
                row=row, column=1, sticky="w", pady=1)
        ttk.Label(spacing, foreground="#555", text=(
            "Shapes you moved by hand stay where they are; F5 re-places everything.")).grid(
            row=len(GAP_FIELDS), column=0, columnspan=2, sticky="w", pady=(4, 0))
        return first

    def buttonbox(self):
        box = ttk.Frame(self)
        ttk.Button(box, text="Reset to defaults", command=self._reset).pack(side=tk.LEFT, padx=(6, 20), pady=6)
        ttk.Button(box, text="OK", width=8, command=self.ok, default=tk.ACTIVE).pack(side=tk.LEFT, padx=3, pady=6)
        ttk.Button(box, text="Apply", width=8, command=self._apply_now).pack(side=tk.LEFT, padx=3, pady=6)
        ttk.Button(box, text="Cancel", width=8, command=self.cancel).pack(side=tk.LEFT, padx=(3, 6), pady=6)
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)
        box.pack()

    # --- state
    def _collect(self) -> DiagramStyle:
        for var, attr in ((self.font_var, "font_size"), (self.label_size_var, "edge_label_size")):
            try:
                setattr(self.style, attr, max(6, min(48, int(float(var.get())))))
            except ValueError:
                pass
        self.style.font_sizes = {}
        for step_type, var in self.type_font_vars.items():
            try:
                size = max(6, min(48, int(float(var.get()))))
            except ValueError:  # blank (or junk): follow the general font size
                continue
            if size != self.style.font_size:
                self.style.font_sizes[step_type] = size
        for attr, _text, lo, hi in GAP_FIELDS:
            try:
                setattr(self.style, attr, max(lo, min(hi, int(float(self.gap_vars[attr].get())))))
            except ValueError:
                pass
        if self.same_label_var.get():
            self.style.edge_label_color = None
        return self.style.copy()

    def _refresh(self) -> None:
        if self.same_label_var.get():
            self.style.edge_label_color = None
        for swatch, getter in self._swatches:
            swatch.configure(background=getter())

    def _reset(self) -> None:
        self.style = DiagramStyle()
        self.font_var.set(str(self.style.font_size))
        self.label_size_var.set(str(self.style.edge_label_size))
        for var in self.type_font_vars.values():
            var.set("")
        for attr, var in self.gap_vars.items():
            var.set(str(getattr(self.style, attr)))
        self.same_label_var.set(True)
        self._refresh()

    def _apply_now(self) -> None:
        self.on_apply(self._collect())

    def apply(self) -> None:
        self.result = self._collect()


class WorkflowApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.steps: list[Step] = []
        self.diagram: Diagram | None = None
        self.selected: tuple[str, str] | None = None  # ("node", id) | ("edge", key)
        self.path: Path | None = None
        self.dirty = False
        self.history = History()
        self.zoom = 1.0
        self._drag: tuple[float, float] | None = None  # last pointer position (model coords)
        self._drag_moved = False
        self._connect_from: str | None = None  # step id while dragging a new connection
        self._edge_drag: dict | None = None  # dragging a segment ("bend") or the label of the selected arrow
        self._sel_line: LineItem | None = None  # the selected arrow as last drawn
        self._cell_editor: tk.Widget | None = None
        self._tag_owner: dict[str, tuple[str, str]] = {}
        self._scrollregion = (0.0, 0.0, 1.0, 1.0)
        self._scene_bounds = (0.0, 0.0, 0.0, 0.0)
        self._png_options = (2, False)

        root.title("WorkflowGen")
        root.geometry("1280x780")
        root.minsize(900, 520)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._build_menu()
        self._build_ui()

        self.steps = sample_steps()
        self._refresh_table()
        self.generate(record=False)
        self.dirty = False
        self._update_title()

    # ------------------------------------------------------------------ UI
    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="New", accelerator="Ctrl+N", command=self.new)
        file_menu.add_command(label="Import table…", accelerator="Ctrl+O", command=self.import_table)
        file_menu.add_command(label="Save table", accelerator="Ctrl+S", command=self.save_table)
        file_menu.add_command(label="Save table as…", accelerator="Ctrl+Shift+S", command=self.save_table_as)
        file_menu.add_separator()
        export_menu = tk.Menu(file_menu, tearoff=False)
        for kind in ("png", "svg", "pdf", "eps"):
            export_menu.add_command(label=f"{kind.upper()}…", command=lambda k=kind: self.export(k))
        file_menu.add_cascade(label="Export", menu=export_menu)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.quit)
        menubar.add_cascade(label="File", menu=file_menu)

        self.edit_menu = tk.Menu(menubar, tearoff=False)
        self.edit_menu.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo)
        self.edit_menu.add_command(label="Redo", accelerator="Ctrl+Y", command=self.redo)
        self.edit_menu.add_separator()
        self.edit_menu.add_command(label="Copy rows", accelerator="Ctrl+C", command=self.copy_rows)
        self.edit_menu.add_command(label="Paste rows", accelerator="Ctrl+V", command=self.paste_rows)
        menubar.add_cascade(label="Edit", menu=self.edit_menu)

        diagram_menu = tk.Menu(menubar, tearoff=False)
        diagram_menu.add_command(label="Generate workflow", accelerator="F5", command=self.generate)
        diagram_menu.add_command(label="Style…", command=self.edit_style)
        self.direction_var = tk.StringVar(value=VERTICAL)
        layout_menu = tk.Menu(diagram_menu, tearoff=False)
        for value, text in ((VERTICAL, "Top to bottom"), (HORIZONTAL, "Left to right")):
            layout_menu.add_radiobutton(label=text, value=value, variable=self.direction_var,
                                        command=lambda v=value: self.set_direction(v))
        diagram_menu.add_cascade(label="Layout", menu=layout_menu)
        diagram_menu.add_separator()
        diagram_menu.add_command(label="Zoom in", accelerator="Ctrl++", command=self.zoom_in)
        diagram_menu.add_command(label="Zoom out", accelerator="Ctrl+-", command=self.zoom_out)
        diagram_menu.add_command(label="Actual size", accelerator="Ctrl+0", command=lambda: self.set_zoom(1.0))
        diagram_menu.add_command(label="Fit to window", command=self.fit)
        menubar.add_cascade(label="Diagram", menu=diagram_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="How to use", command=self.show_help)
        menubar.add_cascade(label="Help", menu=help_menu)
        self.root.config(menu=menubar)

        r = self.root
        r.bind("<Control-n>", lambda e: self.new())
        r.bind("<Control-o>", lambda e: self.import_table())
        r.bind("<Control-s>", lambda e: self.save_table())
        r.bind("<Control-S>", lambda e: self.save_table_as())
        r.bind("<F5>", lambda e: self.generate())
        r.bind("<Control-z>", lambda e: self._history_key(self.undo))
        r.bind("<Control-y>", lambda e: self._history_key(self.redo))
        r.bind("<Control-Z>", lambda e: self._history_key(self.redo))
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            r.bind(seq, lambda e: self.zoom_in())
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            r.bind(seq, lambda e: self.zoom_out())
        r.bind("<Control-0>", lambda e: self.set_zoom(1.0))

    def _build_ui(self) -> None:
        self.status = ttk.Label(self.root, anchor="w", padding=(6, 2))
        self.status.pack(fill=tk.X, side=tk.BOTTOM)

        paned = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        # --- left: table
        left = ttk.Frame(paned, padding=6)
        paned.add(left, weight=0)
        ttk.Label(left, text="Steps", font=("Segoe UI", 11, "bold")).pack(anchor="w")

        table_frame = ttk.Frame(left)
        table_frame.pack(fill=tk.BOTH, expand=True, pady=(4, 4))
        self.tree = ttk.Treeview(table_frame, columns=FIELDS, show="headings", selectmode="extended")
        for col in FIELDS:
            self.tree.heading(col, text=HEADINGS[col])
            self.tree.column(col, width=COL_WIDTHS[col], stretch=(col == "name"))
        vsb = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        t = self.tree
        for tint in THREAD_TINTS:
            t.tag_configure(f"tint{tint}", background=tint)
        t.bind("<Double-1>", self._on_tree_double_click)
        t.bind("<Return>", lambda e: self._edit_selected_cell("name"))
        t.bind("<Delete>", lambda e: self.delete_step())
        t.bind("<<TreeviewSelect>>", self._on_tree_select)
        t.bind("<Control-c>", lambda e: self.copy_rows())
        t.bind("<Control-v>", lambda e: (self.paste_rows(), "break")[1])
        t.bind("<Control-a>", lambda e: t.selection_set(t.get_children()))
        t.bind("<Button-3>", self._on_tree_right_click)

        buttons = ttk.Frame(left)
        buttons.pack(fill=tk.X)
        for text, cmd in (("Add", self.add_step), ("Insert above", lambda: self.add_step(above=True)),
                          ("Delete", self.delete_step), ("▲", lambda: self.move_step(-1)),
                          ("▼", lambda: self.move_step(1))):
            ttk.Button(buttons, text=text, command=cmd, width=len(text) + 3 if len(text) > 1 else 3).pack(
                side=tk.LEFT, padx=(0, 3))

        ttk.Label(
            left, wraplength=480, foreground="#555", justify=tk.LEFT,
            text=("Double-click a cell to edit it. Targets are step IDs (comma-separated for several). "
                  "The ID prefix is the thread: S1, S2… is one thread, c1, c2… another, d1… another. "
                  f"Blank Next / Yes = the next row of the same thread, '{NO_TARGET}' = no connection. "
                  "Align ↔ = a step (e.g. in another thread) to put on the same row. "
                  "Type \\n in a name to start a new line. Ctrl+V pastes rows copied from Excel."),
        ).pack(anchor="w", pady=(6, 4))

        ttk.Button(left, text="Generate workflow ▶", command=self.generate).pack(fill=tk.X, pady=(2, 6))

        ttk.Label(left, text="Checks").pack(anchor="w")
        self.issues = tk.Listbox(left, height=6, activestyle="none", foreground="#b71c1c")
        self.issues.pack(fill=tk.X)

        # --- right: toolbar, diagram, properties
        right = ttk.Frame(paned, padding=(0, 6, 6, 6))
        paned.add(right, weight=1)

        toolbar = ttk.Frame(right)
        toolbar.pack(fill=tk.X, pady=(0, 4))
        ttk.Button(toolbar, text="−", width=3, command=self.zoom_out).pack(side=tk.LEFT)
        self.zoom_label = ttk.Label(toolbar, text="100%", width=6, anchor="center")
        self.zoom_label.pack(side=tk.LEFT)
        ttk.Button(toolbar, text="+", width=3, command=self.zoom_in).pack(side=tk.LEFT)
        ttk.Button(toolbar, text="100%", width=6, command=lambda: self.set_zoom(1.0)).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(toolbar, text="Fit", width=5, command=self.fit).pack(side=tk.LEFT, padx=(3, 0))
        ttk.Label(toolbar, text="   Layout").pack(side=tk.LEFT)
        for value, text in ((VERTICAL, "↓ Top to bottom"), (HORIZONTAL, "→ Left to right")):
            ttk.Radiobutton(toolbar, text=text, value=value, variable=self.direction_var, style="Toolbutton",
                            command=lambda v=value: self.set_direction(v)).pack(side=tk.LEFT, padx=(3, 0))
        ttk.Label(toolbar, foreground="#555", text=(
            "   Drag a selected shape's blue handle onto another shape to connect them · "
            "right-click empty space to add a step")).pack(side=tk.LEFT)

        canvas_frame = ttk.Frame(right)
        canvas_frame.pack(fill=tk.BOTH, expand=True)
        self.canvas = tk.Canvas(canvas_frame, background="white", highlightthickness=1,
                                highlightbackground="#ccc")
        hsb = ttk.Scrollbar(canvas_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        vsb2 = ttk.Scrollbar(canvas_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=hsb.set, yscrollcommand=vsb2.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vsb2.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)

        c = self.canvas
        c.bind("<ButtonPress-1>", self._on_canvas_press)
        c.bind("<B1-Motion>", self._on_canvas_drag)
        c.bind("<ButtonRelease-1>", self._on_canvas_release)
        c.bind("<Double-Button-1>", self._on_canvas_double_click)
        c.bind("<Button-3>", self._on_canvas_right_click)
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(int(-e.delta / 120), "units"))
        c.bind("<Shift-MouseWheel>", lambda e: c.xview_scroll(int(-e.delta / 120), "units"))
        c.bind("<Control-MouseWheel>",
               lambda e: self.set_zoom(self.zoom * (1.1 if e.delta > 0 else 1 / 1.1), anchor=(e.x, e.y)))
        for key, (dx, dy) in {"<Left>": (-1, 0), "<Right>": (1, 0), "<Up>": (0, -1), "<Down>": (0, 1)}.items():
            c.bind(key, lambda e, dx=dx, dy=dy: self._nudge(dx, dy, 10 if e.state & 0x1 else 1))
        c.bind("<Escape>", lambda e: self._cancel_connect() or self._select(None))
        c.bind("<Delete>", lambda e: self._delete_selected_item())
        c.bind("<Control-v>", lambda e: self.paste_rows())

        self.props = ttk.LabelFrame(right, text="Selected item", padding=6)
        self.props.pack(fill=tk.X, pady=(6, 0))
        self._show_properties()

    # ------------------------------------------------------------ undo / redo
    def _snapshot(self) -> dict:
        return {
            "steps": [s.to_dict() for s in self.steps],
            "diagram": self.diagram.to_dict() if self.diagram is not None else None,
        }

    def _checkpoint(self, merge_key: str | None = None) -> None:
        """Record the current state; call *before* every change."""
        self.history.push(self._snapshot(), merge_key)
        self._update_edit_menu()

    def _restore(self, state: dict) -> None:
        self.steps = [Step.from_dict(d) for d in state["steps"]]
        self.diagram = Diagram.from_dict(state["diagram"]) if state["diagram"] is not None else None
        self.selected = None
        self._steps_changed()

    def _history_key(self, action) -> str | None:
        try:
            focus = self.root.focus_get()
        except KeyError:
            focus = None
        if _is_text_widget(focus):
            return None  # let text fields keep their own key handling
        action()
        return "break"

    def undo(self) -> None:
        self._close_cell_editor()
        state = self.history.undo(self._snapshot())
        if state is None:
            self._set_status("Nothing to undo.")
        else:
            self._restore(state)
            self._set_status("Undone.")
        self._update_edit_menu()

    def redo(self) -> None:
        self._close_cell_editor()
        state = self.history.redo(self._snapshot())
        if state is None:
            self._set_status("Nothing to redo.")
        else:
            self._restore(state)
            self._set_status("Redone.")
        self._update_edit_menu()

    def _update_edit_menu(self) -> None:
        self.edit_menu.entryconfigure(0, state=tk.NORMAL if self.history.can_undo else tk.DISABLED)
        self.edit_menu.entryconfigure(1, state=tk.NORMAL if self.history.can_redo else tk.DISABLED)

    # ------------------------------------------------------------ table
    def _refresh_table(self, select_index: int | None = None) -> None:
        self.tree.delete(*self.tree.get_children())
        threads = step_threads(self.steps)
        main = main_thread(self.steps, threads)
        others = [t for t in dict.fromkeys(threads) if t != main]
        for i, step in enumerate(self.steps):
            tint = "" if threads[i] == main else THREAD_TINTS[others.index(threads[i]) % len(THREAD_TINTS)]
            self.tree.insert("", tk.END, iid=str(i), values=[getattr(step, f) for f in FIELDS],
                             tags=(f"tint{tint}",) if tint else ())
        if select_index is not None and 0 <= select_index < len(self.steps):
            self.tree.selection_set(str(select_index))
            self.tree.see(str(select_index))

    def _selected_indices(self) -> list[int]:
        return sorted(int(i) for i in self.tree.selection())

    def _selected_index(self) -> int | None:
        sel = self._selected_indices()
        return sel[0] if sel else None

    def _steps_changed(self, select_index: int | None = None) -> None:
        """Call after any table edit: refresh table, checks and diagram."""
        self._refresh_table(select_index)
        self.issues.delete(0, tk.END)
        problems = validate(self.steps)
        for issue in problems:
            self.issues.insert(tk.END, issue)
        if not problems:
            self.issues.insert(tk.END, "✓ No problems found.")
            self.issues.itemconfig(0, foreground="#2e7d32")
        if self.diagram is not None:
            self.diagram.sync(self.steps)
            if self.selected and self.selected[0] == "node" and self.selected[1] not in self.diagram.nodes:
                self.selected = None
            if self.selected and self.selected[0] == "edge" and \
                    self.selected[1] not in {e.key for e in build_edges(self.steps)}:
                self.selected = None
            self._redraw()
            self._show_properties()
        self._set_dirty()

    def add_step(self, above: bool = False) -> None:
        index = self._selected_index()
        if index is None:
            index = len(self.steps)
        elif not above:
            index = self._selected_indices()[-1] + 1
        # New rows join the thread of the row they are placed next to.
        neighbour = self.steps[index - 1] if 0 < index <= len(self.steps) and not above else (
            self.steps[index] if index < len(self.steps) else None)
        prefix = self._prefix_for(neighbour)
        self._checkpoint()
        step = Step(unique_id(self.steps, prefix), START if not self.steps else SEQUENTIAL, "New step")
        self.steps.insert(index, step)
        self._steps_changed(index)
        self._edit_cell(index, "name")

    def _prefix_for(self, step: Step | None) -> str:
        """ID prefix for a new step in the same thread as ``step``."""
        if step is None:
            return "S"
        prefix = id_prefix(step.id)
        if prefix is not None:
            return prefix
        # IDs without a number inherit the thread of the row above: find that thread's prefix.
        thread = step_threads(self.steps)[self.steps.index(step)]
        for other in self.steps:
            p = id_prefix(other.id)
            if p is not None and p.lower() == thread:
                return p
        return "S"

    def delete_step(self) -> None:
        indices = self._selected_indices()
        if not indices:
            return
        self._checkpoint()
        for index in reversed(indices):
            del self.steps[index]
        self._steps_changed(min(indices[0], len(self.steps) - 1))
        if len(indices) > 1:
            self._set_status(f"Deleted {len(indices)} steps.")

    def move_step(self, delta: int) -> None:
        indices = self._selected_indices()
        if len(indices) != 1:
            if indices:
                self._set_status("Select a single row to move it.")
            return
        index = indices[0]
        if not 0 <= index + delta < len(self.steps):
            return
        self._checkpoint()
        self.steps[index], self.steps[index + delta] = self.steps[index + delta], self.steps[index]
        self._steps_changed(index + delta)

    def copy_rows(self) -> None:
        indices = self._selected_indices()
        if not indices:
            self._set_status("Select table rows to copy.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(storage.steps_to_tsv([self.steps[i] for i in indices]))
        self._set_status(f"Copied {len(indices)} row(s) — paste into Excel or back into this table.")

    def paste_rows(self) -> None:
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = ""
        pasted = storage.parse_pasted_rows(text, self.steps)
        if not pasted:
            self._set_status("Clipboard has no table rows to paste.")
            return
        indices = self._selected_indices()
        index = indices[-1] + 1 if indices else len(self.steps)
        self._checkpoint()
        self.steps[index:index] = pasted
        self._steps_changed(index)
        self.tree.selection_set([str(i) for i in range(index, index + len(pasted))])
        self._set_status(f"Pasted {len(pasted)} row(s).")

    def _on_tree_right_click(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
        menu = tk.Menu(self.root, tearoff=False)
        menu.add_command(label="Add step below", command=self.add_step)
        menu.add_command(label="Insert step above", command=lambda: self.add_step(above=True))
        menu.add_command(label="Delete", command=self.delete_step)
        menu.add_separator()
        menu.add_command(label="Copy rows", command=self.copy_rows)
        menu.add_command(label="Paste rows", command=self.paste_rows)
        menu.tk_popup(event.x_root, event.y_root)

    def _on_tree_select(self, _event=None) -> None:
        index = self._selected_index()
        if index is not None and index < len(self.steps) and self.diagram is not None:
            sid = self.steps[index].id
            if sid in self.diagram.nodes and self.selected != ("node", sid):
                self.selected = ("node", sid)
                self._redraw()
                self._show_properties()

    def _on_tree_double_click(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) != "cell":
            return
        row = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)  # "#1".."#6"
        if row and col:
            self._edit_cell(int(row), FIELDS[int(col[1:]) - 1])

    def _edit_selected_cell(self, field: str) -> None:
        index = self._selected_index()
        if index is not None:
            self._edit_cell(index, field)

    def _edit_cell(self, index: int, field: str) -> None:
        self._close_cell_editor()
        iid = str(index)
        self.tree.see(iid)
        self.tree.update_idletasks()
        bbox = self.tree.bbox(iid, field)
        if not bbox:
            return
        x, y, w, h = bbox
        step = self.steps[index]
        var = tk.StringVar(value=getattr(step, field))
        if field == "type":
            editor = ttk.Combobox(self.tree, textvariable=var, values=STEP_TYPES, state="readonly")
        elif field in TARGET_FIELDS:
            targets = [NO_TARGET] + [s.id for s in self.steps if s.id and s is not step]
            editor = ttk.Combobox(self.tree, textvariable=var, values=targets)
            editor.select_range(0, tk.END)
        elif field == "align":
            # Steps of other threads first: that is what alignment is usually for.
            threads = step_threads(self.steps)
            own = threads[index]
            others = [s.id for s, t in zip(self.steps, threads) if s.id and t != own]
            same = [s.id for s, t in zip(self.steps, threads) if s.id and t == own and s is not step]
            editor = ttk.Combobox(self.tree, textvariable=var, values=[""] + others + same)
            editor.select_range(0, tk.END)
        else:
            editor = ttk.Entry(self.tree, textvariable=var)
            editor.select_range(0, tk.END)
        if step.type == LOOP and field in LOOP_HINTS:
            self._set_status(LOOP_HINTS[field])
        editor.place(x=x, y=y, width=max(w, 90), height=h)
        editor.focus_set()
        self._cell_editor = editor

        def commit(_event=None):
            if self._cell_editor is not editor:
                return
            self._close_cell_editor()
            self._commit_cell(index, field, var.get().strip())

        def move(d_row: int, d_col: int) -> str:
            """Commit, then edit the neighbouring cell (rows clamp, columns wrap)."""
            commit()
            col = FIELDS.index(field) + d_col
            row = index
            if col >= len(FIELDS):
                col, row = 0, row + 1
            elif col < 0:
                col, row = len(FIELDS) - 1, row - 1
            row = min(max(row + d_row, 0), len(self.steps) - 1)
            if row < 0:
                return "break"
            self.tree.selection_set(str(row))
            self.tree.focus(str(row))
            self._edit_cell(row, FIELDS[col])
            return "break"

        def commit_and_next(_event=None):
            return move(0, 1)

        def at_edge(direction: int) -> bool:
            # Left/Right move the caret inside the text; only at its ends do they leave the cell.
            if str(editor.cget("state")) == "readonly":
                return True
            if editor.selection_present():
                return False
            pos = editor.index(tk.INSERT)
            return pos == 0 if direction < 0 else pos >= len(var.get())

        def horizontal(direction: int):
            return move(0, direction) if at_edge(direction) else None

        def post_dropdown(_event=None):
            editor.tk.call("ttk::combobox::Post", editor)
            return "break"

        def focus_out(_event=None):
            # A combobox's drop-down list takes focus while open: don't commit then.
            self.root.after(150, check_focus)

        def check_focus():
            if self._cell_editor is not editor:
                return
            try:
                focus = self.root.focus_get()
            except KeyError:  # Tk raises this while the drop-down list has focus
                return
            if focus is not None and str(focus).startswith(str(editor)):
                return
            commit()

        if isinstance(editor, ttk.Combobox):
            editor.bind("<<ComboboxSelected>>", commit)
            # Up/Down move between rows, so the drop-down list opens with Alt+Down / F4.
            editor.bind("<Alt-Down>", post_dropdown)
            editor.bind("<F4>", post_dropdown)
        editor.bind("<Return>", commit)
        editor.bind("<Tab>", commit_and_next)
        editor.bind("<Shift-Tab>", lambda e: move(0, -1))
        if self.root.tk.call("tk", "windowingsystem") == "x11":
            editor.bind("<ISO_Left_Tab>", lambda e: move(0, -1))
        editor.bind("<Up>", lambda e: move(-1, 0))
        editor.bind("<Down>", lambda e: move(1, 0))
        editor.bind("<Left>", lambda e: horizontal(-1))
        editor.bind("<Right>", lambda e: horizontal(1))
        editor.bind("<FocusOut>", focus_out)
        editor.bind("<Escape>", lambda e: self._close_cell_editor())

    def _close_cell_editor(self) -> None:
        if self._cell_editor is not None:
            editor, self._cell_editor = self._cell_editor, None
            editor.destroy()
            self.tree.focus_set()

    def _commit_cell(self, index: int, field: str, value: str) -> None:
        if index >= len(self.steps):
            return
        step = self.steps[index]
        if getattr(step, field) == value:
            return
        if field == "id":
            if not value:
                messagebox.showerror("Invalid ID", "Step ID cannot be empty.", parent=self.root)
                return
            if any(s.id == value for s in self.steps if s is not step):
                messagebox.showerror("Invalid ID", f"ID '{value}' is already used.", parent=self.root)
                return
            self._checkpoint()
            old = step.id
            rename_step(self.steps, old, value)
            if self.diagram is not None:
                self.diagram.rename_node(old, value)
                if self.selected == ("node", old):
                    self.selected = ("node", value)
        else:
            self._checkpoint()
            setattr(step, field, value)
        self._steps_changed(index)

    # ---------------------------------------------------------- diagram
    def generate(self, record: bool = True) -> None:
        if record:
            self._checkpoint()
        if not self.steps:
            direction = self.diagram.direction if self.diagram is not None else VERTICAL
            self.diagram = Diagram()
            self.diagram.direction = direction
        else:
            self.diagram = Diagram.generate(self.steps, previous=self.diagram)
        self.selected = None
        self._steps_changed(self._selected_index())  # also redraws
        self.root.after_idle(lambda: self.fit(max_zoom=1.0))
        self._set_status(f"Workflow generated: {len(self.diagram.nodes)} steps.")

    def edit_style(self) -> None:
        """Diagram → Style…: background, default fonts/colours, arrow and label look."""
        if self.diagram is None:
            self.diagram = Diagram()
        dialog = StyleDialog(self.root, self.diagram.style, self.apply_style)
        if dialog.result is not None:
            self.apply_style(dialog.result)

    def set_direction(self, direction: str) -> None:
        """Diagram → Layout: flow top to bottom or left to right. Re-places every shape."""
        if self.diagram is None:
            self.diagram = Diagram()
        if self.diagram.direction == direction:
            return
        self._checkpoint()
        self.diagram.direction = direction
        self.diagram.sync(self.steps, relayout_all=True)  # positions from the other direction make no sense
        self._after_adjust()
        self.root.after_idle(lambda: self.fit(max_zoom=1.0))
        text = "left to right" if direction == HORIZONTAL else "top to bottom"
        self._set_status(f"Layout: {text} (Ctrl+Z to undo).")

    def apply_style(self, style: DiagramStyle) -> None:
        if self.diagram is None or style.to_dict() == self.diagram.style.to_dict():
            return
        self._checkpoint()
        self.diagram.style = style
        self.diagram.sync(self.steps)  # font size can change shape heights: re-place unpinned shapes
        self._after_adjust()
        self._set_status("Diagram style changed (Ctrl+Z to undo).")

    def _redraw(self, update_scroll: bool = True) -> None:
        c = self.canvas
        c.delete("all")
        self._tag_owner.clear()
        # Keep the Layout menu and toolbar in step after undo, open, new.
        self.direction_var.set(self.diagram.direction if self.diagram is not None else VERTICAL)
        if self.diagram is None:
            return
        z = self.zoom
        scene = build_scene(self.steps, self.diagram)
        if c.cget("background") != scene.background:
            c.configure(background=scene.background)
        tags: dict[tuple[str, str], str] = {}

        def tag_for(owner):
            if owner not in tags:
                tags[owner] = f"o{len(tags)}"
                self._tag_owner[tags[owner]] = owner
            return tags[owner]

        def flat(points):
            return [v * z for p in points for v in p]

        selected_shape = None
        self._sel_line = None
        for item in scene.items:
            tag = tag_for(item.owner)
            is_sel = item.owner == self.selected
            if isinstance(item, LineItem):
                c.create_line(*flat(item.points), fill=SELECT_COLOR if is_sel else item.color,
                              width=max(1.0, (item.width + (1.5 if is_sel else 0)) * z), tags=(tag,),
                              arrow=tk.LAST if item.arrow else tk.NONE,
                              arrowshape=(ARROW_LENGTH * z, ARROW_LENGTH * z, ARROW_HALF_WIDTH * z))
                if is_sel:
                    self._sel_line = item
            elif isinstance(item, ShapeItem):
                width = max(1.0, item.width * z)
                if item.kind == "oval":
                    c.create_oval(*flat(item.points), fill=item.fill, outline=item.outline, width=width, tags=(tag,))
                else:
                    c.create_polygon(*flat(item.points), fill=item.fill, outline=item.outline, width=width,
                                     tags=(tag,))
                if is_sel:
                    selected_shape = item
            elif isinstance(item, TextItem):
                line_h = item.size * LINE_HEIGHT
                top = item.y - (len(item.lines) - 1) * line_h / 2
                color = SELECT_COLOR if is_sel and item.owner[0] == "edge" else item.color
                for i, line in enumerate(item.lines):
                    c.create_text(item.x * z, (top + i * line_h) * z, text=line, fill=color,
                                  font=("Helvetica", -max(1, round(item.size * z))), anchor=item.anchor,
                                  tags=(tag, "label") if item.is_label else (tag,))
        if selected_shape is not None:
            xs = [p[0] * z for p in selected_shape.points]
            ys = [p[1] * z for p in selected_shape.points]
            c.create_rectangle(min(xs) - 5, min(ys) - 5, max(xs) + 5, max(ys) + 5,
                               outline=SELECT_COLOR, dash=(4, 3), width=1.5)
            step = self._selected_step()
            if step is not None and step.type != END:
                hx, hy = max(xs) + 5, max(ys) + 5
                handle_tag = "handle"
                self._tag_owner[handle_tag] = ("handle", step.id)
                c.create_oval(hx - HANDLE_RADIUS, hy - HANDLE_RADIUS, hx + HANDLE_RADIUS, hy + HANDLE_RADIUS,
                              fill=SELECT_COLOR, outline="white", width=1.5, tags=(handle_tag,))
                c.create_text(hx, hy, text="+", fill="white", font=("Helvetica", -11, "bold"), tags=(handle_tag,))
        if self._sel_line is not None:
            # Square handles in the middle of each segment of the selected arrow: drag to move it sideways.
            for i, hx, hy, _direction in self._sel_line.handles:
                bend_tag = f"bend{i}"
                self._tag_owner[bend_tag] = ("bend", str(i))
                r = BEND_HANDLE
                c.create_rectangle(hx * z - r, hy * z - r, hx * z + r, hy * z + r, fill="white",
                                   outline=SELECT_COLOR, width=1.5, tags=(bend_tag,))
        self._scene_bounds = scene.bounds()
        if update_scroll:
            bx0, by0, bx1, by1 = self._scene_bounds
            m = SCROLL_MARGIN
            self._scrollregion = (bx0 * z - m, by0 * z - m, bx1 * z + m, by1 * z + m)
            c.configure(scrollregion=self._scrollregion)

    # ------------------------------------------------------------ zoom
    def set_zoom(self, zoom: float, anchor: tuple[int, int] | None = None) -> None:
        """Change zoom; ``anchor`` (widget pixel coords) stays over the same diagram point."""
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        c = self.canvas
        if anchor is None:
            anchor = (c.winfo_width() // 2, c.winfo_height() // 2)
        mx, my = c.canvasx(anchor[0]) / self.zoom, c.canvasy(anchor[1]) / self.zoom
        self.zoom = zoom
        self._redraw()
        x0, y0, x1, y1 = self._scrollregion
        if x1 > x0 and y1 > y0:
            c.xview_moveto((mx * zoom - anchor[0] - x0) / (x1 - x0))
            c.yview_moveto((my * zoom - anchor[1] - y0) / (y1 - y0))
        self.zoom_label.configure(text=f"{round(zoom * 100)}%")

    def zoom_in(self) -> None:
        self.set_zoom(self.zoom * 1.25)

    def zoom_out(self) -> None:
        self.set_zoom(self.zoom / 1.25)

    def fit(self, max_zoom: float = 1.5, _retries: int = 20) -> None:
        self.canvas.update_idletasks()
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        bx0, by0, bx1, by1 = self._scene_bounds
        if bx1 <= bx0:
            return
        if cw < 50 or ch < 50:  # window not laid out yet (e.g. right after start-up): try again shortly
            if _retries > 0:
                self.root.after(50, lambda: self.fit(max_zoom, _retries - 1))
            return
        avail_w, avail_h = cw - 2 * SCROLL_MARGIN + 40, ch - 2 * SCROLL_MARGIN + 40
        zoom = max(MIN_ZOOM, min(max_zoom, avail_w / (bx1 - bx0), avail_h / (by1 - by0)))
        self.zoom = zoom
        self._redraw()
        # Centre the drawing in the window.
        x0, y0, x1, y1 = self._scrollregion
        cx, cy = (bx0 + bx1) / 2 * zoom, (by0 + by1) / 2 * zoom
        self.canvas.xview_moveto((cx - cw / 2 - x0) / (x1 - x0))
        self.canvas.yview_moveto((cy - ch / 2 - y0) / (y1 - y0))
        self.zoom_label.configure(text=f"{round(zoom * 100)}%")

    # ------------------------------------------------------- canvas input
    def _owner_at(self, x: float, y: float) -> tuple[str, str] | None:
        """Owner of the topmost item at canvas coords (x, y)."""
        for item in reversed(self.canvas.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            for tag in self.canvas.gettags(item):
                if tag in self._tag_owner:
                    return self._tag_owner[tag]
        return None

    def _canvas_xy(self, event) -> tuple[float, float]:
        """Event position in canvas (screen, zoomed) coordinates."""
        return self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)

    def _model_xy(self, event) -> tuple[float, float]:
        """Event position in diagram coordinates (zoom removed)."""
        x, y = self._canvas_xy(event)
        return x / self.zoom, y / self.zoom

    def _select(self, owner) -> None:
        self.selected = owner
        self.history.break_merge()
        if owner and owner[0] == "node":
            for i, s in enumerate(self.steps):
                if s.id == owner[1]:
                    self.tree.selection_set(str(i))
                    self.tree.see(str(i))
                    break
        self._redraw()
        self._show_properties()

    def _on_canvas_press(self, event) -> None:
        self.canvas.focus_set()
        cx, cy = self._canvas_xy(event)
        owner = self._owner_at(cx, cy)
        if owner and owner[0] == "handle":
            self._connect_from = owner[1]
            self.canvas.create_line(cx, cy, cx, cy, fill=SELECT_COLOR, width=2, dash=(6, 4), arrow=tk.LAST,
                                    tags=("rubber",))
            return
        if owner and owner[0] == "bend":
            self._start_bend_drag(int(owner[1]), event)
            return
        if owner and owner[0] == "edge" and self._label_at(cx, cy):
            if owner != self.selected:
                self._select(owner)
            view = self.diagram.edges.get(owner[1])
            self._edge_drag = {"kind": "label", "key": owner[1], "start": self._model_xy(event),
                               "orig": (view.label_dx, view.label_dy) if view else (0.0, 0.0)}
            self._drag_moved = False
            return
        self._drag = self._model_xy(event) if owner and owner[0] == "node" else None
        self._drag_moved = False
        if owner != self.selected:
            self._select(owner)

    def _label_at(self, x: float, y: float) -> bool:
        """Is the topmost item at canvas coords (x, y) an arrow label?"""
        for item in reversed(self.canvas.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            tags = self.canvas.gettags(item)
            if any(t in self._tag_owner for t in tags):
                return "label" in tags
        return False

    def _start_bend_drag(self, index: int, event) -> None:
        line = self._sel_line
        if line is None or not self.selected or self.selected[0] != "edge" or index >= len(line.route):
            return
        key = self.selected[1]
        view = self.diagram.edges.get(key)
        bends = list(view.bends) if view and view.route == line.route else []
        bends += [0.0] * (len(line.route) - len(bends))
        self._edge_drag = {"kind": "bend", "key": key, "index": index, "direction": line.route[index],
                           "route": line.route, "start": self._model_xy(event), "bends": bends}
        self._drag_moved = False

    def _drag_edge(self, event) -> None:
        d = self._edge_drag
        x, y = self._model_xy(event)
        sx, sy = d["start"]
        if not self._drag_moved:
            if abs(x - sx) + abs(y - sy) < 2 / self.zoom:  # ignore the jitter of a plain click
                return
            self._checkpoint()
            self._drag_moved = True
        view = self.diagram.edge_view(d["key"])
        if d["kind"] == "bend":
            bends = list(d["bends"])
            value = bends[d["index"]] + ((y - sy) if d["direction"] == "h" else (x - sx))
            bends[d["index"]] = 0.0 if abs(value) < BEND_SNAP else round(value)
            view.bends, view.route = (bends, d["route"]) if any(bends) else ([], "")
        else:
            view.label_dx, view.label_dy = round(d["orig"][0] + x - sx), round(d["orig"][1] + y - sy)
        self._set_dirty()
        self._redraw(update_scroll=False)

    def _on_canvas_drag(self, event) -> None:
        if self._edge_drag is not None:
            self._drag_edge(event)
            return
        if self._connect_from is not None:
            x0, y0, *_ = self.canvas.coords("rubber")
            self.canvas.coords("rubber", x0, y0, *self._canvas_xy(event))
            return
        if self._drag is None or self.diagram is None or not self.selected:
            return
        if not self._drag_moved:
            self._checkpoint()
            self._drag_moved = True
        x, y = self._model_xy(event)
        view = self.diagram.nodes[self.selected[1]]
        view.x += x - self._drag[0]
        view.y += y - self._drag[1]
        view.pinned = True
        self._drag = (x, y)
        self._set_dirty()
        self._redraw(update_scroll=False)

    def _on_canvas_release(self, event) -> None:
        if self._edge_drag is not None:
            moved, self._edge_drag = self._drag_moved, None
            if moved:
                self._redraw()
                self._show_properties()  # enables "Reset path"
                self._set_status("Arrow adjusted. Right-click it, then Reset arrow path, to go back to automatic.")
            return
        if self._connect_from is not None:
            src = self._connect_from
            self._cancel_connect()
            target = self._owner_at(*self._canvas_xy(event))
            if target and target[0] == "node" and target[1] != src:
                self._connect(src, target[1], event)
            return
        if self._drag is not None:
            self._drag = None
            self._redraw()

    def _cancel_connect(self) -> None:
        self._connect_from = None
        self.canvas.delete("rubber")

    def _nudge(self, dx: int, dy: int, step: int) -> None:
        if self.diagram and self.selected and self.selected[0] == "node":
            self._checkpoint(merge_key=f"nudge:{self.selected[1]}")
            view = self.diagram.nodes[self.selected[1]]
            view.x += dx * step
            view.y += dy * step
            view.pinned = True
            self._set_dirty()
            self._redraw()

    def _on_canvas_double_click(self, event) -> None:
        owner = self._owner_at(*self._canvas_xy(event))
        if owner and owner[0] == "bend":
            owner = self.selected
        if owner is None or owner[0] == "handle":
            return
        self._select(owner)
        if owner[0] == "node":
            self._rename_node()
        else:
            self._edit_edge_label()

    def _on_canvas_right_click(self, event) -> None:
        owner = self._owner_at(*self._canvas_xy(event))
        if owner and owner[0] == "bend":
            owner = self.selected
        menu = tk.Menu(self.root, tearoff=False)
        if owner is None or owner[0] == "handle":
            mx, my = self._model_xy(event)
            add_menu = tk.Menu(menu, tearoff=False)
            thread_menu = tk.Menu(menu, tearoff=False)
            for t in STEP_TYPES:
                add_menu.add_command(label=t, command=lambda t=t: self._add_step_at(t, mx, my))
                thread_menu.add_command(label=t, command=lambda t=t: self._add_step_at(t, mx, my, new_thread=True))
            menu.add_cascade(label="Add step here (nearest thread)", menu=add_menu)
            menu.add_cascade(label="Start new thread here", menu=thread_menu)
            menu.add_separator()
            menu.add_command(label="Fit to window", command=self.fit)
            menu.add_command(label="Generate workflow (re-layout)", command=self.generate)
        else:
            self._select(owner)
            if owner[0] == "node":
                menu.add_command(label="Rename…", command=self._rename_node)
                menu.add_command(label="Insert step after…", command=self._insert_step_after)
                step = self._selected_step()
                if step is not None and step.type != END:
                    menu.add_command(label="Branch into new thread…", command=self._branch_new_thread)
                menu.add_command(label="Delete step", command=self._delete_selected_item)
                menu.add_separator()
                menu.add_command(label="Fill colour…", command=lambda: self._pick_node_color("fill"))
                menu.add_command(label="Outline colour…", command=lambda: self._pick_node_color("outline"))
                menu.add_command(label="Text colour…", command=lambda: self._pick_node_color("text_color"))
                menu.add_separator()
                menu.add_command(label="Reset style", command=self._reset_node_style)
                menu.add_command(label="Return to auto position", command=self._unpin_node)
            else:
                menu.add_command(label="Edit label…", command=self._edit_edge_label)
                menu.add_command(label="Colour…", command=self._pick_edge_color)
                menu.add_command(label="Reset style", command=self._reset_edge)
                view = self.diagram.edges.get(owner[1])
                menu.add_command(label="Reset arrow path", command=self._reset_edge_path,
                                 state=tk.NORMAL if view and view.has_adjusted_path() else tk.DISABLED)
                menu.add_separator()
                menu.add_command(label="Delete arrow", command=self._delete_selected_item)
        menu.tk_popup(event.x_root, event.y_root)

    # ------------------------------------------- structure edits from the diagram
    def _step_by_id(self, sid: str) -> Step | None:
        return next((s for s in self.steps if s.id == sid), None)

    def _connect(self, src: str, dst: str, event=None) -> None:
        step = self._step_by_id(src)
        if step is None:
            return
        if step.type == END:
            self._set_status("End steps can't have outgoing arrows.")
            return
        if step.type == CONDITION and event is not None:
            yes_free = not any(e.src == src and e.kind == "yes" for e in build_edges(self.steps))
            order = ("yes", "no") if yes_free else ("no", "yes")
            menu = tk.Menu(self.root, tearoff=False)
            for kind in order:
                menu.add_command(label=f"{kind.capitalize()} branch", command=lambda k=kind: self._do_connect(src, dst, k))
            menu.tk_popup(event.x_root, event.y_root)
            return
        if step.type == LOOP and event is not None:
            menu = tk.Menu(self.root, tearoff=False)
            for kind, text in (("yes", "Yes (condition met, go on)"), ("no", "No (retry from here)"),
                               ("out", "Out of tries (exception)")):
                menu.add_command(label=text, command=lambda k=kind: self._do_connect(src, dst, k))
            menu.tk_popup(event.x_root, event.y_root)
            return
        self._do_connect(src, dst, None)

    def _do_connect(self, src: str, dst: str, kind: str | None) -> None:
        if any(e.src == src and e.dst == dst and (kind is None or e.kind == kind) for e in build_edges(self.steps)):
            self._set_status(f"{src} is already connected to {dst}.")
            return
        before = self._snapshot()
        used = add_connection(self.steps, src, dst, kind)
        if used is None:
            self._set_status(f"Cannot connect {src} to {dst}.")
            return
        self.history.push(before)
        self._update_edit_menu()
        self.selected = ("edge", edge_key(src, dst, used))
        index = next(i for i, s in enumerate(self.steps) if s.id == src)
        self._steps_changed(index)
        self._set_status(f"Connected {src} → {dst} ({used}).")

    def _ask_new_step_name(self, step_type: str) -> str | None:
        return simpledialog.askstring("New step", f"Name of the new {step_type} step:", initialvalue="New step",
                                      parent=self.root)

    def _nearest_step(self, x: float, y: float) -> Step | None:
        if self.diagram is None:
            return None
        best = min(((vx.x - x) ** 2 + (vx.y - y) ** 2, sid) for sid, vx in self.diagram.nodes.items()) \
            if self.diagram.nodes else None
        return self._step_by_id(best[1]) if best else None

    def _add_step_at(self, step_type: str, x: float, y: float, new_thread: bool = False) -> None:
        """Append a step placed at (x, y): in the thread of the nearest shape, or in a new thread."""
        name = self._ask_new_step_name(step_type)
        if name is None:
            return
        self._checkpoint()
        prefix = new_thread_prefix(self.steps) if new_thread else self._prefix_for(self._nearest_step(x, y))
        if self.steps and not new_thread:
            # The new row becomes the last of its thread: stop the previous last row linking to it silently.
            last = last_in_thread(self.steps, prefix.lower())
            if last is not None:
                freeze_implicit(self.steps, last)
        step = Step(unique_id(self.steps, prefix), step_type, name)
        self.steps.append(step)
        if self.diagram is None:
            self.diagram = Diagram()
        self.diagram.nodes[step.id] = NodeView(x=x, y=y, pinned=True)
        self.selected = ("node", step.id)
        self._steps_changed(len(self.steps) - 1)

    def _insert_step_after(self) -> None:
        step = self._selected_step()
        if step is None:
            return
        name = self._ask_new_step_name(SEQUENTIAL)
        if name is None:
            return
        self._checkpoint()
        index = self.steps.index(step) + 1
        new = Step(unique_id(self.steps, self._prefix_for(step)), SEQUENTIAL, name)
        self.steps.insert(index, new)
        self.selected = ("node", new.id)
        self._steps_changed(index)

    def _branch_new_thread(self) -> None:
        """Start a new thread (c1, d1, …) connected from the selected step."""
        step = self._selected_step()
        if step is None or step.type == END:
            return
        prefix = new_thread_prefix(self.steps)
        name = simpledialog.askstring("New thread", f"Name of the first step of thread '{prefix}':",
                                      initialvalue="New step", parent=self.root)
        if name is None:
            return
        before = self._snapshot()
        new = Step(unique_id(self.steps, prefix), SEQUENTIAL, name)  # blank Next: later rows of the thread link up
        self.steps.append(new)
        used = add_connection(self.steps, step.id, new.id)  # conditions: first free branch (usually No)
        if used is None:
            self.steps.remove(new)
            return
        self.history.push(before)
        self._update_edit_menu()
        self.selected = ("node", new.id)
        self._steps_changed(len(self.steps) - 1)
        self._set_status(f"Started thread '{prefix}' at {new.id} ({step.id} → {new.id}, {used}). "
                         f"Add more rows with IDs {prefix}2, {prefix}3… to extend it.")

    def _delete_selected_item(self) -> None:
        if not self.selected or self.diagram is None:
            return
        kind, ref = self.selected
        if kind == "node":
            step = self._step_by_id(ref)
            if step is None:
                return
            self._checkpoint()
            self.steps.remove(step)
            self.selected = None
            self._steps_changed()
            self._set_status(f"Deleted step {ref}.")
        elif kind == "edge":
            src, dst, edge_kind = parse_edge_key(ref)
            before = self._snapshot()
            if remove_connection(self.steps, src, dst, edge_kind):
                self.history.push(before)
                self._update_edit_menu()
                self.diagram.edges.pop(ref, None)
                self.selected = None
                self._steps_changed()
                self._set_status(f"Removed arrow {src} → {dst}.")

    # ------------------------------------------------- item adjustments
    def _selected_step(self) -> Step | None:
        if self.selected and self.selected[0] == "node":
            return self._step_by_id(self.selected[1])
        return None

    def _after_adjust(self, refresh_props: bool = True) -> None:
        self._set_dirty()
        self._redraw()
        if refresh_props:
            self._show_properties()

    def _rename_node(self) -> None:
        step = self._selected_step()
        if step is None:
            return
        name = simpledialog.askstring("Rename step", "Step name:", initialvalue=step.name, parent=self.root)
        if name is not None:
            self._set_step_name(step, name)

    def _set_step_name(self, step: Step, name: str) -> None:
        if name != step.name and step in self.steps:
            self._checkpoint()
            step.name = name
            self._refresh_table(self.steps.index(step))
            self._after_adjust(refresh_props=False)

    def _pick_node_color(self, attr: str) -> None:
        step = self._selected_step()
        if step is None:
            return
        view = self.diagram.nodes[step.id]
        current = getattr(self.diagram.node_style(view, step), attr)
        color = colorchooser.askcolor(color=current, parent=self.root)[1]
        if color:
            self._checkpoint()
            setattr(view, attr, color)
            self._after_adjust()

    def _reset_node_style(self) -> None:
        step = self._selected_step()
        if step is not None:
            self._checkpoint()
            self.diagram.nodes[step.id].reset_style()
            self._after_adjust()

    def _unpin_node(self) -> None:
        step = self._selected_step()
        if step is not None:
            self._checkpoint()
            self.diagram.nodes[step.id].pinned = False
            self.diagram.sync(self.steps)
            self._after_adjust()

    def _edit_edge_label(self) -> None:
        if not (self.selected and self.selected[0] == "edge"):
            return
        key = self.selected[1]
        view = self.diagram.edges.get(key)
        current = view.label if view and view.label is not None else self._default_edge_label(key)
        label = simpledialog.askstring("Edit arrow label", "Label (empty for none):", initialvalue=current,
                                       parent=self.root)
        if label is not None and label != current:
            self._checkpoint()
            self.diagram.edge_view(key).label = label
            self._after_adjust()

    def _default_edge_label(self, key: str) -> str:
        src, _dst, kind = parse_edge_key(key)
        return default_edge_label(kind, self._step_by_id(src))

    def _reset_edge_path(self) -> None:
        """Back to the automatic route and label position (keeps label text and colours)."""
        if not (self.selected and self.selected[0] == "edge"):
            return
        view = self.diagram.edges.get(self.selected[1])
        if view is not None and view.has_adjusted_path():
            self._checkpoint()
            view.reset_path()
            self._after_adjust()

    def _pick_edge_color(self) -> None:
        if not (self.selected and self.selected[0] == "edge"):
            return
        view = self.diagram.edges.get(self.selected[1])
        color = colorchooser.askcolor(color=(view.color if view and view.color else self.diagram.style.edge_color),
                                      parent=self.root)[1]
        if color:
            self._checkpoint()
            self.diagram.edge_view(self.selected[1]).color = color
            self._after_adjust()

    def _reset_edge(self) -> None:
        if self.selected and self.selected[0] == "edge" and self.selected[1] in self.diagram.edges:
            self._checkpoint()
            self.diagram.edges.pop(self.selected[1], None)
            self._after_adjust()

    def _show_properties(self) -> None:
        for child in self.props.winfo_children():
            child.destroy()
        step = self._selected_step()
        if step is not None and self.diagram is not None and step.id in self.diagram.nodes:
            self._node_properties(step)
        elif self.selected and self.selected[0] == "edge" and self.diagram is not None:
            self._edge_properties(self.selected[1])
        else:
            self.props.configure(text="Selected item")
            ttk.Label(self.props, foreground="#555", text=(
                "Click a shape or arrow to adjust it. Drag shapes to move them (arrow keys nudge, Shift = ×10). "
                "Double-click to rename; right-click for more options; Delete removes the selection.")).pack(
                anchor="w")

    def _color_button(self, parent, text: str, color: str, command) -> None:
        frame = ttk.Frame(parent)
        frame.pack(side=tk.LEFT, padx=(0, 8))
        tk.Label(frame, background=color, width=2, relief=tk.SOLID, borderwidth=1).pack(side=tk.LEFT)
        ttk.Button(frame, text=text, command=command).pack(side=tk.LEFT, padx=(2, 0))

    def _node_properties(self, step: Step) -> None:
        view = self.diagram.nodes[step.id]
        style = self.diagram.node_style(view, step)  # height as drawn (grown to fit the text)
        thread = step_threads(self.steps)[self.steps.index(step)]
        self.props.configure(text=f"Step {step.id} ({step.type}, thread '{thread_label(thread)}')")

        row1 = ttk.Frame(self.props)
        row1.pack(fill=tk.X)
        ttk.Label(row1, text="Name").pack(side=tk.LEFT)
        name_var = tk.StringVar(value=step.name)
        name_entry = ttk.Entry(row1, textvariable=name_var, width=36)
        name_entry.pack(side=tk.LEFT, padx=(4, 12))
        apply_name = lambda e=None: self._set_step_name(step, name_var.get())
        name_entry.bind("<Return>", apply_name)
        name_entry.bind("<FocusOut>", apply_name)

        for label, attr, lo, hi in (("Width", "w", 40, 800), ("Height", "h", 20, 600), ("Font", "font_size", 6, 48)):
            ttk.Label(row1, text=label).pack(side=tk.LEFT)
            var = tk.StringVar(value=str(int(getattr(style, attr))))
            spin = ttk.Spinbox(row1, from_=lo, to=hi, increment=1 if attr == "font_size" else 10,
                               textvariable=var, width=5)
            spin.pack(side=tk.LEFT, padx=(4, 10))

            def apply_number(_e=None, attr=attr, var=var, lo=lo, hi=hi):
                try:
                    value = max(lo, min(hi, int(float(var.get()))))
                except ValueError:
                    return
                if step.id in self.diagram.nodes and value != getattr(self.diagram.node_style(view, step), attr):
                    self._checkpoint(merge_key=f"{attr}:{step.id}")
                    setattr(view, attr, value)
                    self._after_adjust(refresh_props=False)

            spin.configure(command=apply_number)
            spin.bind("<Return>", apply_number)
            spin.bind("<FocusOut>", apply_number)

        row2 = ttk.Frame(self.props)
        row2.pack(fill=tk.X, pady=(6, 0))
        self._color_button(row2, "Fill…", style.fill, lambda: self._pick_node_color("fill"))
        self._color_button(row2, "Outline…", style.outline, lambda: self._pick_node_color("outline"))
        self._color_button(row2, "Text…", style.text_color, lambda: self._pick_node_color("text_color"))
        ttk.Button(row2, text="Reset style", command=self._reset_node_style).pack(side=tk.LEFT, padx=(8, 4))
        auto = ttk.Button(row2, text="Auto position", command=self._unpin_node)
        auto.pack(side=tk.LEFT)
        if not view.pinned:
            auto.state(["disabled"])

    def _edge_properties(self, key: str) -> None:
        view = self.diagram.edges.get(key)
        src, dst, _kind = parse_edge_key(key)
        self.props.configure(text=f"Arrow {src} → {dst}")
        row = ttk.Frame(self.props)
        row.pack(fill=tk.X)
        ttk.Label(row, text="Label").pack(side=tk.LEFT)
        current = view.label if view and view.label is not None else self._default_edge_label(key)
        var = tk.StringVar(value=current)
        entry = ttk.Entry(row, textvariable=var, width=24)
        entry.pack(side=tk.LEFT, padx=(4, 12))

        def apply_label(_e=None):
            edge = self.diagram.edges.get(key)
            now = edge.label if edge and edge.label is not None else self._default_edge_label(key)
            if var.get() != now:
                self._checkpoint()
                self.diagram.edge_view(key).label = var.get()
                self._after_adjust(refresh_props=False)

        entry.bind("<Return>", apply_label)
        entry.bind("<FocusOut>", apply_label)

        ttk.Label(row, text="Label size").pack(side=tk.LEFT)
        size_now = (view.label_size if view and view.label_size else None) or self.diagram.style.edge_label_size
        size_var = tk.StringVar(value=str(size_now))
        size_spin = ttk.Spinbox(row, from_=6, to=48, increment=1, textvariable=size_var, width=4)
        size_spin.pack(side=tk.LEFT, padx=(4, 12))

        def apply_size(_e=None):
            try:
                value = max(6, min(48, int(float(size_var.get()))))
            except ValueError:
                return
            edge = self.diagram.edges.get(key)
            now = (edge.label_size if edge and edge.label_size else None) or self.diagram.style.edge_label_size
            if value != now:
                self._checkpoint(merge_key=f"label_size:{key}")
                self.diagram.edge_view(key).label_size = value
                self._after_adjust(refresh_props=False)

        size_spin.configure(command=apply_size)
        size_spin.bind("<Return>", apply_size)
        size_spin.bind("<FocusOut>", apply_size)

        self._color_button(row, "Colour…", (view.color if view and view.color else self.diagram.style.edge_color),
                           self._pick_edge_color)
        ttk.Button(row, text="Reset style", command=self._reset_edge).pack(side=tk.LEFT, padx=(8, 4))
        ttk.Button(row, text="Delete arrow", command=self._delete_selected_item).pack(side=tk.LEFT)

        row2 = ttk.Frame(self.props)
        row2.pack(fill=tk.X, pady=(6, 0))
        reset = ttk.Button(row2, text="Reset path", command=self._reset_edge_path)
        reset.pack(side=tk.LEFT)
        if not (view and view.has_adjusted_path()):
            reset.state(["disabled"])
        ttk.Label(row2, foreground="#555", text=(
            "  Drag the white squares to move parts of the arrow sideways; drag the label to move it.")).pack(
            side=tk.LEFT)

    # ------------------------------------------------------------- files
    def _set_dirty(self) -> None:
        self.dirty = True
        self._update_title()

    def _update_title(self) -> None:
        name = self.path.name if self.path else "Untitled"
        self.root.title(f"WorkflowGen — {name}{' *' if self.dirty else ''}")

    def _set_status(self, text: str) -> None:
        self.status.configure(text=text)

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel("Unsaved changes", "Save changes to the table first?", parent=self.root)
        if answer is None:
            return False
        return self.save_table() if answer else True

    def new(self) -> None:
        if not self._confirm_discard():
            return
        self.steps, self.diagram, self.selected, self.path = [], None, None, None
        self.generate(record=False)
        self.history.clear()
        self._update_edit_menu()
        self.dirty = False
        self._update_title()

    def import_table(self) -> None:
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(title="Import table", filetypes=OPEN_TYPES, parent=self.root)
        if not path:
            return
        try:
            steps, diagram = storage.load_table(path)
        except Exception as exc:  # noqa: BLE001 - show any parse error to the user
            messagebox.showerror("Import failed", f"Could not read {path}:\n{exc}", parent=self.root)
            return
        self.steps, self.selected, self.path = steps, None, Path(path)
        if diagram is not None:
            self.diagram = diagram
            self._steps_changed()
            self.root.after_idle(lambda: self.fit(max_zoom=1.0))
        else:
            self.diagram = None
            self.generate(record=False)
        self.history.clear()
        self._update_edit_menu()
        self.dirty = False
        self._update_title()
        self._set_status(f"Imported {len(steps)} steps from {path}")

    def save_table(self) -> bool:
        if self.path is None:
            return self.save_table_as()
        return self._write_table(self.path)

    def save_table_as(self) -> bool:
        path = filedialog.asksaveasfilename(title="Save table", defaultextension=".json", filetypes=TABLE_TYPES,
                                            initialfile=self.path.name if self.path else "workflow.json",
                                            parent=self.root)
        if not path:
            return False
        return self._write_table(Path(path))

    def _write_table(self, path: Path) -> bool:
        try:
            storage.save_table(path, self.steps, self.diagram)
        except OSError as exc:
            messagebox.showerror("Save failed", str(exc), parent=self.root)
            return False
        self.path = path
        self.dirty = False
        self._update_title()
        note = " (table only; use JSON to keep diagram adjustments)" if path.suffix.lower() == ".csv" else ""
        self._set_status(f"Saved {path}{note}")
        return True

    def export(self, kind: str) -> None:
        """Export the diagram as ``kind`` ("png", "svg", "pdf" or "eps")."""
        if self.diagram is None or not self.diagram.nodes:
            messagebox.showinfo("Nothing to export", "Add steps and generate the workflow first.", parent=self.root)
            return
        scene = build_scene(self.steps, self.diagram)
        if kind == "png":
            dialog = PngOptionsDialog(self.root, scene, *self._png_options)
            if dialog.result is None:
                return
            self._png_options = dialog.result
        stem = self.path.stem if self.path else "workflow"
        path = filedialog.asksaveasfilename(
            title=f"Export {kind.upper()}", defaultextension=f".{kind}", initialfile=f"{stem}.{kind}",
            filetypes=[(EXPORT_NAMES[kind], f"*.{kind}")], parent=self.root)
        if not path:
            return
        try:
            if kind == "png":
                scale, transparent = self._png_options
                export.export_png(scene, path, scale=scale, transparent=transparent)
            else:
                export.EXPORTERS[kind](scene, path, title=stem)
        except OSError as exc:
            messagebox.showerror("Export failed", str(exc), parent=self.root)
            return
        self._set_status(f"Exported {path}")

    def show_help(self) -> None:
        messagebox.showinfo("How to use", (
            "1. Build the step table: Add / Insert / Delete / ▲▼, double-click a cell to edit (Tab = next cell).\n"
            "   Types: start, end, sequential, condition.\n"
            f"   Next / Yes / No hold target step IDs. Blank Next or Yes = next row of the same thread; "
            f"'{NO_TARGET}' = none.\n"
            "   Threads: the ID prefix groups steps. S1, S2… is one thread, c1, c2… another, d1… another.\n"
            "   A condition's Yes/No can point into any thread (e.g. No → c1), and a thread can jump back\n"
            "   (e.g. c2 Next → S2). Each thread is drawn in its own column. Right-click a step →\n"
            "   'Branch into new thread' to start one.\n"
            "   Align ↔: the ID of a step (usually in another thread) to put on the same row of the diagram.\n"
            "   Type \\n in a name to start a new line in the shape (e.g. Check\\nstock); shapes grow to fit.\n"
            "   Ctrl+C / Ctrl+V copy and paste rows (works with Excel).\n\n"
            "2. Generate workflow (F5) lays the diagram out automatically. Table edits update it live.\n\n"
            "3. Edit the diagram:\n"
            "   • drag shapes; arrow keys nudge (Shift = ×10)\n"
            "   • drag the blue + handle of a selected shape onto another shape to connect them\n"
            "   • right-click empty space to add a step; right-click a shape/arrow for more\n"
            "   • Delete removes the selected step or arrow; double-click renames\n"
            "   • the panel below the diagram sets size, font, colours and arrow labels\n"
            "   • Ctrl+wheel or the toolbar zooms; Fit shows the whole workflow\n"
            "   Moved shapes stay put; 'Generate workflow' re-lays out everything (styles are kept).\n\n"
            "4. Ctrl+Z / Ctrl+Y undo and redo any change.\n\n"
            "5. File menu: save/import the table (JSON keeps diagram adjustments, CSV is table only) and export "
            "PNG, SVG, PDF or EPS."), parent=self.root)

    def quit(self) -> None:
        if self._confirm_discard():
            self.root.destroy()


def main() -> None:
    root = tk.Tk()
    ttk.Style(root).theme_use("vista" if "vista" in ttk.Style(root).theme_names() else "clam")
    WorkflowApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
