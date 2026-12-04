"""The properties panel part of the GUI."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .model import Step, parse_edge_key, step_threads, thread_label


class PropertiesPanelMixin:
    """The 'Selected item' panel under the diagram. Mixed into ``WorkflowApp``."""

    def _show_properties(self) -> None:
        for child in self.props.winfo_children():
            child.destroy()
        step = self._selected_step()
        if step is not None and self.diagram is not None and step.id in self.diagram.nodes:
            ids = self._selected_node_ids()
            if len(ids) > 1:
                self._group_properties(step, ids)
            else:
                self._node_properties(step)
        elif self.selected and self.selected[0] == "edge" and self.diagram is not None:
            self._edge_properties(self.selected[1])
        else:
            self.props.configure(text="Selected item")
            ttk.Label(self.props, foreground="#555", text=(
                "Click a shape or arrow to adjust it. Drag shapes to move them (arrow keys nudge, Shift = ×10). "
                "Ctrl+click or Shift+click, or drag a box around shapes, to select several. "
                "Double-click to rename; right-click for more options; Delete removes the selection.")).pack(
                anchor="w")

    def _group_properties(self, step: Step, ids: list[str]) -> None:
        """Several shapes selected: colours, reset and auto position apply to all of them."""
        style = self.diagram.node_style(self.diagram.nodes[step.id], step)
        shown = ", ".join(ids) if len(ids) <= 8 else ", ".join(ids[:8]) + ", …"
        self.props.configure(text=f"{len(ids)} shapes selected ({shown})")
        row = ttk.Frame(self.props)
        row.pack(fill=tk.X)
        self._color_button(row, "Fill…", style.fill, lambda: self._pick_node_color("fill"))
        self._color_button(row, "Outline…", style.outline, lambda: self._pick_node_color("outline"))
        self._color_button(row, "Text…", style.text_color, lambda: self._pick_node_color("text_color"))
        ttk.Button(row, text="Reset style", command=self._reset_node_style).pack(side=tk.LEFT, padx=(8, 4))
        auto = ttk.Button(row, text="Auto position", command=self._unpin_node)
        auto.pack(side=tk.LEFT, padx=(0, 4))
        if not any(self.diagram.nodes[sid].pinned for sid in ids):
            auto.state(["disabled"])
        ttk.Button(row, text=f"Delete {len(ids)} steps", command=self._delete_selected_item).pack(side=tk.LEFT)
        ttk.Label(self.props, foreground="#555", text=(
            "Drag any of them or use the arrow keys to move them together. "
            "Ctrl+click or Shift+click adds or removes a shape.")).pack(
            anchor="w", pady=(6, 0))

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
