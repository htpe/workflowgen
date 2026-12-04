"""Tkinter GUI: step table on the left, interactive workflow diagram on the right."""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import export, storage
from .canvas_panel import CanvasPanelMixin
from .diagram import HORIZONTAL, VERTICAL, Diagram, DiagramStyle
from .dialogs import PngOptionsDialog, StyleDialog, _is_text_widget
from .history import History
from .model import FIELDS, NO_TARGET, Step, build_edges, sample_steps, validate
from .properties_panel import PropertiesPanelMixin
from .scene import LineItem, build_scene
from .table_panel import TablePanelMixin
from .ui_constants import COL_WIDTHS, EXPORT_NAMES, HEADINGS, OPEN_TYPES, SHIFT_MASK, TABLE_TYPES, THREAD_TINTS


class WorkflowApp(TablePanelMixin, CanvasPanelMixin, PropertiesPanelMixin):
    """Main window: the table (``TablePanelMixin``), the diagram (``CanvasPanelMixin``) and the
    properties panel (``PropertiesPanelMixin``) share this object's state."""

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
        self.selection: set[str] = set()  # selected step IDs (contains the primary node of ``selected``)
        self._marquee: tuple[tuple[float, float], bool] | None = None  # rubber band: (start, Ctrl held)
        self._click_reselect: tuple[str, str] | None = None  # group member pressed: a plain click selects it alone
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
            c.bind(key, lambda e, dx=dx, dy=dy: self._nudge(dx, dy, 10 if e.state & SHIFT_MASK else 1))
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
            "   Types: start, end, sequential, condition, loop.\n"
            f"   Next / Yes / No hold target step IDs. Blank Next or Yes = next row of the same thread; "
            f"'{NO_TARGET}' = none.\n"
            "   Threads: the ID prefix groups steps. S1, S2… is one thread, c1, c2… another, d1… another.\n"
            "   A condition's Yes/No can point into any thread (e.g. No → c1), and a thread can jump back\n"
            "   (e.g. c2 Next → S2). Each thread is drawn in its own column. Right-click a step →\n"
            "   'Branch into new thread' to start one.\n"
            "   Loop (retry): the name is the condition; Yes = go on, No = the step to retry (blank = the row\n"
            "   above), Tries = maximum number of tries, Out of tries = where to go when they are used up.\n"
            "   Align ↔: the ID of a step (usually in another thread) to put on the same row of the diagram.\n"
            "   Type \\n in a name to start a new line in the shape (e.g. Check\\nstock); shapes grow to fit.\n"
            "   Ctrl+C / Ctrl+V copy and paste rows (works with Excel).\n\n"
            "2. Generate workflow (F5) lays the diagram out automatically. Table edits update it live.\n\n"
            "3. Edit the diagram:\n"
            "   • drag shapes; arrow keys nudge (Shift = ×10)\n"
            "   • Ctrl+click, Shift+click or drag a box on empty space to select several shapes; they move,\n"
            "     change colour and are deleted together\n"
            "   • select an arrow, then drag its white squares to move it sideways or its label to move the label\n"
            "   • drag the blue + handle of a selected shape onto another shape to connect them\n"
            "   • right-click empty space to add a step; right-click a shape/arrow for more\n"
            "   • Delete removes the selected step or arrow; double-click renames\n"
            "   • the panel below the diagram sets size, font, colours and arrow labels\n"
            "   • Ctrl+wheel or the toolbar zooms; Fit shows the whole workflow\n"
            "   • Diagram → Layout: top to bottom or left to right; Diagram → Style…: colours, fonts, spacing\n"
            "   Moved shapes stay put; 'Generate workflow' re-lays out everything (styles are kept).\n\n"
            "4. Ctrl+Z / Ctrl+Y undo and redo any change.\n\n"
            "5. File menu: save/import the table (JSON keeps diagram adjustments, CSV is table only) and export "
            "PNG, SVG, PDF or EPS.\n"
            "   Command line: python -m workflowgen table.csv -o diagram.svg (see the README)."), parent=self.root)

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
