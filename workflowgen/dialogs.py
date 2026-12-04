"""Dialogs of the GUI: PNG export options and the diagram style."""
from __future__ import annotations

import tkinter as tk
from tkinter import colorchooser, simpledialog, ttk

from . import export
from .diagram import DiagramStyle
from .model import STEP_TYPES
from .ui_constants import GAP_FIELDS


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
