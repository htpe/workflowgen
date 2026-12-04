# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

- Run the app: `python -m workflowgen`
- Export without the GUI: `python -m workflowgen examples/retry_loop.csv -o out.svg` (`cli.py`: no Tk import; it
  uses `storage` → `cli.build_diagram` → `build_scene` → `export`, so it is also the quickest way to look at a
  layout change)
- All tests: `python -m pytest`
- Single test: `python -m pytest tests/test_workflowgen.py::test_eps_export`
- Only dependency is Pillow (`pip install -r requirements.txt`); Tkinter ships with Python. No Ghostscript or PDF
  libraries are needed or installed.

## Architecture

The data flows in one direction: **table → diagram state → scene → renderers**.

- `model.py`: `Step` rows (`id, type, name, next, yes, no, align, tries, out`; `FIELDS` sets the column order used everywhere).
  Adding a column means updating `FIELDS`, the `Step` dataclass, `rename_step`, `validate`,
  `ui_constants.HEADINGS`/`COL_WIDTHS`, and the storage `_ALIASES` if needed.
  `build_edges`/`outgoing_targets` turn rows into connections:
  - A blank `next`/`yes` means "the next row of the same **thread**" (unless that row is a start step). The thread
    is the ID prefix before the trailing number (`step_threads`: c1, c2 → "c"; IDs without a number inherit the
    thread of the row above). Use `following_in_thread`, never `index + 1`. `unique_id(steps, prefix)` numbers
    within a thread.
  - `loop` steps are a retry check: the name is the condition, `tries` the maximum number of tries (blank = no
    limit). `yes` = condition met, go on (blank = following row), `no` = not met, the step to retry (blank = the
    *previous* row of the thread, `previous_in_thread`), `out` = tries used up, the exception path. Loops don't use
    `next` (`Step.from_dict` moves an old loop's `next` into `no`). Target columns are listed in `TARGET_FIELDS`
    (also the edge kinds). Draw a loop's text with `display_text(step)` (adds "(max N tries)") and get arrow labels
    from `default_edge_label(kind, step)` ("Yes"/"No"/"Out of tries").
  - `NO_TARGET` (`-`) means explicitly no connection.
  - Targets are comma-separated IDs.

  `add_connection`/`remove_connection` work on the *effective* targets, so implicit links are preserved, and
  `remove_connection` writes `-` when a blank would bring a link back. `freeze_implicit` makes a row's implicit link
  explicit before a row is appended after it. `validate` returns user-facing messages; it never raises.
- `textfit.py`: text measuring shared by the layout and the scene: `shape_kind`, `wrap_text` (splits at real
  newlines and at the two characters `\n` typed in a name, then wraps), `text_area_width`, `fitted_height`.
  `NodeView.style(step_type, name)` uses it to grow an automatic height (`h is None`) to fit the text. Always pass
  the name where the drawn size matters (layout sizes, scene, properties panel).
- `layout.py`: `auto_layout` finds back edges (loops) with a DFS from start steps. It ranks the nodes by longest
  path (`_ranks`), then repeats the ranking with minimum ranks until every `Step.align` pair (`align_pairs`) shares a
  row. Impossible pairs, where one step reaches the other, are skipped (`align_conflicts`, also reported by
  `validate` through a local import, since layout imports model). It then
  places children under their parents and puts condition "No" branches to the right. The x positions are computed
  per thread, using only parents in the same thread; each thread's block is then shifted right of the previous one
  (`THREAD_GAP`), main thread first. The gaps are parameters (`step_gap`, `branch_gap`, `thread_gap`). `Diagram.sync`
  passes them in from `DiagramStyle`, which also holds `loop_gap` for `_loop_route`; the module constants are only
  the defaults. It uses fixed coordinates with no normalisation, so pinned and auto-placed nodes
  stay in the same coordinate space.
- `diagram.py`: `Diagram` holds a `NodeView` for each step ID, an `EdgeView` for each edge key (`"src->dst:kind"`)
  and a diagram-wide `DiagramStyle` (`diagram.style`: background, default font size and text colour, fills and
  outlines per step type, arrow colour, label size and colour). Style is resolved in three levels: a NodeView/EdgeView
  field set to `None` falls back to `diagram.style`, which falls back to the built-in defaults. Resolve shapes with
  `diagram.node_style(view, step)` (it passes the name for auto height and the diagram style), not
  `view.style(type)` alone. The style is saved under `"style"` in JSON; files without it get the defaults.
  `Scene.background` carries the background colour to every renderer. `pinned` marks nodes
  the user moved: `sync()` (called after every table edit) re-places only unpinned nodes, and `Diagram.generate()`
  unpins everything but keeps styles. When a step ID changes, call both `model.rename_step` and
  `Diagram.rename_node`.
  `Diagram.direction` is `VERTICAL` (top to bottom, the default) or `HORIZONTAL` (left to right; threads stack
  downwards). It is saved under `"direction"` in JSON. There is only one top-to-bottom layout and router: for
  horizontal diagrams, `sync` and `build_scene` swap x↔y and w↔h, lay out or route, and swap the results back
  (hexagons become `"vhexagon"` in that swapped space). Keep new layout and routing code top-to-bottom only, and
  make label placement work for arrows that leave in any direction.
- `scene.py`: `build_scene` produces backend-neutral `ShapeItem`/`LineItem`/`TextItem` objects, each tagged with an
  owner (`("node", id)` or `("edge", key)`). It handles edge routing: elbows going down, side-by-side straight
  lines, and loop-backs via `_loop_route`. Loops are routed *after* all other edges. They try side detours and then
  a "drop in from above" path, must avoid other shapes' boxes, and if possible must not run along an arrow already
  placed (`_runs_along`; crossing is allowed). It also wraps text and places labels. Arrow labels go next to the
  arrow's *start*, never mid-segment, because mid-segment they can land on a crossing arrow and look like that
  arrow's label.
  Arrows fine-tuned by hand: `EdgeView.bends` holds a sideways shift for each segment of the *automatic* route,
  and `EdgeView.route` holds that route's segment directions (`route_signature`, e.g. `"hvh"`). `apply_bends`
  only applies them while the signature still matches, so a stale adjustment is ignored rather than drawn wrong.
  Shifted end segments get a `BEND_STUB` jog, so arrows still leave and enter their shapes. The shifts are
  relative, so they survive shapes being moved; `Diagram.generate` resets them (`reset_path`). `label_dx`/`label_dy`
  move a label by hand. In the app, a selected arrow shows square handles (`("bend", index)` owners), and label
  text items carry the extra canvas tag `"label"`.
- Four renderers draw the same scene, so a visual change belongs in `scene.py`, not in a renderer:
  - the Tk canvas (`canvas_panel.py::_redraw`), which redraws everything on every change;
  - PNG (`export.render_png`, Pillow);
  - SVG, EPS and PDF, all in `export.py` and written by hand. The PDF centres text using the built-in Helvetica
    width table `_HELVETICA_ASCII`.
- `storage.py`: CSV stores the table only. JSON (`{"format":"workflowgen","steps":[...],"diagram":{...}}`) also
  stores the diagram adjustments. `parse_pasted_rows`/`steps_to_tsv` handle clipboard paste and copy in the Excel
  TSV format.
- `history.py`: undo/redo of JSON snapshots (`WorkflowApp._snapshot()`).
- The GUI is one `WorkflowApp` object (`app.py`: window, menus, undo, files, export) built from mixins that share its
  state through `self`: `table_panel.TablePanelMixin` (the Treeview and cell editors), `canvas_panel.CanvasPanelMixin`
  (drawing, zoom, mouse/keyboard input, edits made in the diagram) and `properties_panel.PropertiesPanelMixin` (the
  "Selected item" panel). The dialogs are in `dialogs.py`, and the GUI constants in `ui_constants.py`.
  `tests/test_gui.py` drives it with fake events. Rules to keep when changing it:
  - **Call `self._checkpoint()` before every mutation.** Use a `merge_key` for repeated small edits (nudges,
    spinbox ticks). For actions that might turn out to be no-ops, take a snapshot first and `history.push` it only
    if something changed.
  - Every table mutation ends with `_steps_changed()`, which refreshes the table, the checks list and the diagram.
  - **Zoom is view-only.** `_redraw` multiplies scene coordinates by `self.zoom`. Use `_canvas_xy` for hit-testing
    (`_owner_at`), and `_model_xy` for anything stored in the diagram.
  - Selection: `self.selected` is the *primary* item (the properties panel, the connector handle and arrows use it),
    and `self.selection` is the set of selected step IDs (Ctrl+click or Shift+click, the rubber band, several table
    rows). It always contains the primary node. `_sync_selection` (run by `_redraw`) resets it to the primary node when code assigns
    `selected` directly. Shape actions loop over `_selected_node_ids()` and take **one** checkpoint for the whole
    group. Select with `_select(owner, toggle=)` / `_select_nodes(ids, primary)`, which also select the table rows.
  - The Treeview row iids are row indexes, not step IDs (IDs may be duplicated or empty while editing). Canvas items
    map back to owners through `_tag_owner`, which includes the connector handle (`("handle", id)`).
  - Combobox cell editors check focus after a delay, because a combobox's drop-down list takes focus while it is
    open.

## Notes

- The tests are headless. To check the GUI, create `WorkflowApp(tk.Tk())`, call its handlers with fake events
  (`SimpleNamespace(x=, y=, x_root=, y_root=, state=0, delta=0)`), then screenshot with `PIL.ImageGrab`. Run it with
  `PYTHONPATH=.` when the script lives outside the repo.
- This is Windows with Git Bash:
  - Give native Python Windows paths (`cygpath -m`), not `/tmp/...`.
  - Heredocs in this shell mangle backslash escapes (`\t`, `\\`), so write Python code with the Write/Edit tools,
    not `cat <<EOF`.
  - Headless Edge hangs here, so it can't be used to render SVG/PDF.
