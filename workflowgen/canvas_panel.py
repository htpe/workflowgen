"""The diagram canvas part of the GUI."""
from __future__ import annotations

import tkinter as tk
from tkinter import colorchooser, simpledialog

from .diagram import VERTICAL, Diagram, NodeView
from .model import (CONDITION, END, LOOP, SEQUENTIAL, STEP_TYPES, Step, add_connection, build_edges,
                    default_edge_label, edge_key, freeze_implicit, last_in_thread, new_thread_prefix, parse_edge_key,
                    remove_connection, unique_id)
from .scene import ARROW_HALF_WIDTH, ARROW_LENGTH, LINE_HEIGHT, LineItem, ShapeItem, TextItem, build_scene
from .ui_constants import (BEND_HANDLE, BEND_SNAP, CONTROL_MASK, HANDLE_RADIUS, MAX_ZOOM, MIN_ZOOM, SCROLL_MARGIN,
                           SELECT_COLOR, SHIFT_MASK)


class CanvasPanelMixin:
    """Diagram canvas: drawing, zoom, mouse/keyboard input and edits made in the diagram. Mixed into ``WorkflowApp``."""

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

        self._sync_selection()
        selected_shapes = []
        self._sel_line = None
        for item in scene.items:
            tag = tag_for(item.owner)
            is_sel = item.owner == self.selected or (item.owner[0] == "node" and item.owner[1] in self.selection)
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
                    selected_shapes.append(item)
            elif isinstance(item, TextItem):
                line_h = item.size * LINE_HEIGHT
                top = item.y - (len(item.lines) - 1) * line_h / 2
                color = SELECT_COLOR if is_sel and item.owner[0] == "edge" else item.color
                for i, line in enumerate(item.lines):
                    c.create_text(item.x * z, (top + i * line_h) * z, text=line, fill=color,
                                  font=("Helvetica", -max(1, round(item.size * z))), anchor=item.anchor,
                                  tags=(tag, "label") if item.is_label else (tag,))
        for shape in selected_shapes:
            xs = [p[0] * z for p in shape.points]
            ys = [p[1] * z for p in shape.points]
            c.create_rectangle(min(xs) - 5, min(ys) - 5, max(xs) + 5, max(ys) + 5,
                               outline=SELECT_COLOR, dash=(4, 3), width=1.5)
            step = self._selected_step()
            # The connector handle only makes sense for a single selected shape.
            if step is not None and step.type != END and len(self.selection) == 1 and shape.owner == self.selected:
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

    # ------------------------------------------------------------ selection
    # ``self.selected`` is the primary item (the properties panel, the connector handle and arrows use it);
    # ``self.selection`` is the set of selected step IDs and always contains the primary node, if there is one.
    def _sync_selection(self) -> None:
        """Keep ``selection`` consistent with ``selected`` after direct assignments and table edits."""
        nodes = self.diagram.nodes if self.diagram is not None else {}
        if not self.selected or self.selected[0] != "node":
            self.selection = set()
        elif self.selected[1] not in self.selection:
            self.selection = {self.selected[1]}  # a new single selection
        else:
            self.selection = {sid for sid in self.selection if sid in nodes}

    def _selected_node_ids(self) -> list[str]:
        """The selected step IDs, in table order."""
        self._sync_selection()
        return [sid for sid in dict.fromkeys(s.id for s in self.steps) if sid in self.selection]

    def _select(self, owner, toggle: bool = False) -> None:
        """Select one item; with ``toggle``, add a node to the selection or take it out."""
        if toggle and owner and owner[0] == "node":
            ids = self._selected_node_ids()
            if owner[1] in ids:
                ids.remove(owner[1])
                primary = self.selected[1] if self.selected and self.selected[1] in ids else (ids[-1] if ids else None)
            else:
                ids.append(owner[1])
                primary = owner[1]
            self._select_nodes(ids, primary)
            return
        if owner and owner[0] == "node":
            self._select_nodes([owner[1]], owner[1])
            return
        self.selected = owner
        self.selection = set()
        self.history.break_merge()
        self._redraw()
        self._show_properties()

    def _select_nodes(self, ids, primary: str | None = None) -> None:
        """Select the steps ``ids`` (``primary`` gets the properties panel) and show their table rows."""
        ids = [sid for sid in ids if self.diagram is not None and sid in self.diagram.nodes]
        if primary not in ids:
            primary = ids[0] if ids else None
        self.selected = ("node", primary) if primary else None
        self.selection = set(ids)
        self.history.break_merge()
        rows = [str(i) for i, s in enumerate(self.steps) if s.id in self.selection]
        if rows:
            self.tree.selection_set(rows)
            first = next(str(i) for i, s in enumerate(self.steps) if s.id == primary)
            self.tree.see(first)
        self._redraw()
        self._show_properties()
        if len(ids) > 1:
            self._set_status(f"{len(ids)} shapes selected: drag one of them or use the arrow keys to move them "
                             "together.")

    def _node_box(self, sid: str) -> tuple[float, float, float, float]:
        """Bounding box of a shape as drawn, in diagram coordinates."""
        view = self.diagram.nodes[sid]
        st = self.diagram.node_style(view, self._step_by_id(sid))
        return view.x - st.w / 2, view.y - st.h / 2, view.x + st.w / 2, view.y + st.h / 2

    def _draw_marquee(self, cx: float, cy: float) -> None:
        """(Re)draw the rubber-band rectangle from its start to canvas point (cx, cy).

        Drawn from the stored start every time, so a canvas redraw in between can't lose it."""
        (sx, sy), _additive = self._marquee
        self.canvas.delete("marquee")
        self.canvas.create_rectangle(sx * self.zoom, sy * self.zoom, cx, cy, outline=SELECT_COLOR, dash=(4, 3),
                                     tags=("marquee",))

    def _finish_marquee(self, event) -> None:
        """Select the shapes touched by the rubber-band rectangle (Ctrl adds them to the selection)."""
        (sx, sy), additive = self._marquee
        self._marquee = None
        self.canvas.delete("marquee")
        x, y = self._model_xy(event)
        if abs(x - sx) + abs(y - sy) < 3 / self.zoom:  # a plain click on empty space
            return
        x0, x1, y0, y1 = min(sx, x), max(sx, x), min(sy, y), max(sy, y)
        hits = []
        for sid in dict.fromkeys(s.id for s in self.steps):
            if sid in self.diagram.nodes:
                bx0, by0, bx1, by1 = self._node_box(sid)
                if bx0 <= x1 and bx1 >= x0 and by0 <= y1 and by1 >= y0:
                    hits.append(sid)
        ids = (self._selected_node_ids() if additive else []) + [h for h in hits if not additive or
                                                                 h not in self.selection]
        primary = self.selected[1] if additive and self.selected and self.selected[0] == "node" else None
        self._select_nodes(ids, primary)

    def _on_canvas_press(self, event) -> None:
        self.canvas.focus_set()
        cx, cy = self._canvas_xy(event)
        owner = self._owner_at(cx, cy)
        # Ctrl or Shift: add to / take out of the selection instead of replacing it.
        ctrl = bool(getattr(event, "state", 0) & (CONTROL_MASK | SHIFT_MASK))
        self._click_reselect = None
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
        if owner is None:
            # Empty space: start a rubber-band selection.
            if not ctrl and self.selected is not None:
                self._select(None)  # redraws the canvas, so draw the rectangle afterwards
            self._marquee = (self._model_xy(event), ctrl)
            self._draw_marquee(cx, cy)
            return
        if owner[0] == "node" and ctrl:
            self._select(owner, toggle=True)
            if owner[1] not in self.selection:
                self._drag = None  # just taken out of the selection
            return
        if owner[0] == "node" and owner[1] in self.selection and len(self.selection) > 1:
            # Pressing on a member of a group drags the whole group; a plain click selects only that shape.
            self._click_reselect = owner
            if owner != self.selected:
                self.selected = owner
                self._redraw()
                self._show_properties()
            return
        if owner != self.selected or len(self.selection) > 1:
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
        if self._marquee is not None:
            self._draw_marquee(*self._canvas_xy(event))
            return
        if self._drag is None or self.diagram is None or not self.selected:
            return
        if not self._drag_moved:
            self._checkpoint()
            self._drag_moved = True
        x, y = self._model_xy(event)
        for sid in self._selected_node_ids():
            view = self.diagram.nodes[sid]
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
        if self._marquee is not None:
            self._finish_marquee(event)
            return
        if self._drag is not None:
            self._drag = None
            reselect, self._click_reselect = self._click_reselect, None
            if reselect is not None and not self._drag_moved:
                self._select(reselect)  # plain click on a member of a group
            else:
                self._redraw()
                if self._drag_moved:
                    self._show_properties()  # the shapes are pinned now: enables "Auto position"

    def _cancel_connect(self) -> None:
        self._connect_from = None
        self.canvas.delete("rubber")

    def _nudge(self, dx: int, dy: int, step: int) -> None:
        ids = self._selected_node_ids() if self.diagram else []
        if ids:
            self._checkpoint(merge_key="nudge:" + ",".join(sorted(ids)))
            for sid in ids:
                view = self.diagram.nodes[sid]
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
        elif owner[0] == "node" and owner[1] in self.selection and len(self.selection) > 1:
            # Right-click on a member of a group: actions for the whole group.
            if owner != self.selected:
                self.selected = owner
                self._redraw()
                self._show_properties()
            n = len(self.selection)
            menu.add_command(label=f"Delete {n} steps", command=self._delete_selected_item)
            menu.add_separator()
            menu.add_command(label=f"Fill colour of {n} shapes…", command=lambda: self._pick_node_color("fill"))
            menu.add_command(label=f"Outline colour of {n} shapes…",
                             command=lambda: self._pick_node_color("outline"))
            menu.add_command(label=f"Text colour of {n} shapes…", command=lambda: self._pick_node_color("text_color"))
            menu.add_separator()
            menu.add_command(label="Reset style", command=self._reset_node_style)
            menu.add_command(label="Return to auto position", command=self._unpin_node)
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
        ids = self._selected_node_ids()
        if kind == "node" and len(ids) > 1:
            self._checkpoint()
            self.steps[:] = [s for s in self.steps if s.id not in self.selection]
            self.selected = None
            self._steps_changed()
            self._set_status(f"Deleted {len(ids)} steps: {', '.join(ids)}.")
        elif kind == "node":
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
        """Pick a colour for the selected shape(s); the primary shape's colour is the starting point."""
        step = self._selected_step()
        if step is None:
            return
        view = self.diagram.nodes[step.id]
        current = getattr(self.diagram.node_style(view, step), attr)
        color = colorchooser.askcolor(color=current, parent=self.root)[1]
        if color:
            self._checkpoint()
            for sid in self._selected_node_ids():
                setattr(self.diagram.nodes[sid], attr, color)
            self._after_adjust()

    def _reset_node_style(self) -> None:
        ids = self._selected_node_ids() if self.diagram is not None else []
        if ids:
            self._checkpoint()
            for sid in ids:
                self.diagram.nodes[sid].reset_style()
            self._after_adjust()

    def _unpin_node(self) -> None:
        ids = self._selected_node_ids() if self.diagram is not None else []
        if ids:
            self._checkpoint()
            for sid in ids:
                self.diagram.nodes[sid].pinned = False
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
