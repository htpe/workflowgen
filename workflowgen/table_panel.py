"""The step table (Treeview) part of the GUI."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from . import storage
from .model import (FIELDS, LOOP, NO_TARGET, SEQUENTIAL, START, STEP_TYPES, TARGET_FIELDS, Step, id_prefix,
                    main_thread, rename_step, step_threads, unique_id)
from .ui_constants import LOOP_HINTS, THREAD_TINTS


class TablePanelMixin:
    """Step table: rows, cell editors, add/delete/move, copy/paste. Mixed into ``WorkflowApp``."""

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
        if self.diagram is None:
            return
        ids = [self.steps[i].id for i in self._selected_indices()
               if i < len(self.steps) and self.steps[i].id in self.diagram.nodes]
        if not ids:
            return
        primary = self.selected[1] if self.selected and self.selected[0] == "node" and self.selected[1] in ids \
            else ids[0]
        if self.selected != ("node", primary) or set(ids) != self.selection:
            # Several rows selected in the table select their shapes too.
            self.selected = ("node", primary)
            self.selection = set(ids)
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
                self.selection = {value if sid == old else sid for sid in self.selection}
                if self.selected == ("node", old):
                    self.selected = ("node", value)
        else:
            self._checkpoint()
            setattr(step, field, value)
        self._steps_changed(index)
