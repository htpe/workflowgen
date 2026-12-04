"""Headless smoke tests of the Tk app: handlers are driven with fake events, the window stays hidden."""
from types import SimpleNamespace

import pytest

tk = pytest.importorskip("tkinter")

from workflowgen.app import WorkflowApp  # noqa: E402
from workflowgen.diagram import HORIZONTAL, VERTICAL  # noqa: E402
from workflowgen.model import edge_key  # noqa: E402


@pytest.fixture(scope="module")
def tk_root():
    # One Tcl interpreter for the module: creating many tk.Tk() in a row is flaky on Windows.
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # no display
        pytest.skip(f"Tk not available: {exc}")
    root.withdraw()
    yield root
    root.destroy()


def _no_dialog(*_args, **_kwargs):
    raise AssertionError("a modal dialog was opened during a GUI test")


@pytest.fixture
def app(tk_root, monkeypatch):
    # A modal dialog would wait forever on a hidden window: fail instead. Tests that need one patch it again.
    from tkinter import colorchooser, filedialog, messagebox, simpledialog

    from workflowgen import app as app_module
    for module, names in ((messagebox, ("showinfo", "showerror", "showwarning", "askyesno", "askyesnocancel",
                                        "askokcancel")),
                          (filedialog, ("askopenfilename", "asksaveasfilename")),
                          (simpledialog, ("askstring",)), (colorchooser, ("askcolor",)),
                          (app_module, ("PngOptionsDialog", "StyleDialog"))):
        for name in names:
            monkeypatch.setattr(module, name, _no_dialog)
    window = tk.Toplevel(tk_root)
    window.withdraw()
    application = WorkflowApp(window)
    # Idle callbacks only: a full update() can deliver a stale menu command from an earlier test's window.
    window.update_idletasks()
    yield application
    application.dirty = False  # no "save changes?" prompt
    window.destroy()


def event_at(app, mx, my, state=0):
    """Fake mouse event over diagram point (mx, my), taking zoom and scrolling into account."""
    c = app.canvas
    cx, cy = mx * app.zoom, my * app.zoom
    return SimpleNamespace(x=cx - c.canvasx(0), y=cy - c.canvasy(0), x_root=0, y_root=0, state=state, delta=0)


def node_xy(app, sid):
    view = app.diagram.nodes[sid]
    return view.x, view.y


def click(app, mx, my, state=0):
    app._on_canvas_press(event_at(app, mx, my, state))
    app._on_canvas_release(event_at(app, mx, my, state))


def drag(app, start, end, state=0):
    app._on_canvas_press(event_at(app, *start, state))
    sx, sy = start
    ex, ey = end
    for t in (0.25, 0.5, 1.0):
        app._on_canvas_drag(event_at(app, sx + (ex - sx) * t, sy + (ey - sy) * t, state))
    app._on_canvas_release(event_at(app, ex, ey, state))


def test_startup_loads_sample(app):
    assert [s.id for s in app.steps] == ["S1", "S2", "S3", "S4", "S5", "S6"]
    assert set(app.diagram.nodes) == {"S1", "S2", "S3", "S4", "S5", "S6"}
    assert not app.dirty
    assert not app.root.title().endswith("*")


def test_click_selects_node_and_tree_row(app):
    click(app, *node_xy(app, "S3"))
    assert app.selected == ("node", "S3")
    assert app.tree.selection() == ("2",)


def test_drag_moves_and_pins_then_undo(app):
    x, y = node_xy(app, "S2")
    drag(app, (x, y), (x + 40, y + 10))
    view = app.diagram.nodes["S2"]
    assert (view.x, view.y) == pytest.approx((x + 40, y + 10))
    assert view.pinned
    assert app.dirty
    app.undo()
    view = app.diagram.nodes["S2"]
    assert (view.x, view.y) == pytest.approx((x, y))
    assert not view.pinned


def test_nudges_merge_into_one_undo_step(app):
    x, y = node_xy(app, "S4")
    click(app, x, y)
    for _ in range(3):
        app._nudge(1, 0, 10)
    assert app.diagram.nodes["S4"].x == pytest.approx(x + 30)
    app.undo()
    assert app.diagram.nodes["S4"].x == pytest.approx(x)


def test_connect_and_delete_arrow(app):
    app._do_connect("S6", "S5", None)
    s6 = app._step_by_id("S6")
    assert "S5" in [t.strip() for t in s6.next.split(",")]
    key = edge_key("S6", "S5", "next")
    assert app.selected == ("edge", key)
    app._delete_selected_item()
    assert "S5" not in [t.strip() for t in app._step_by_id("S6").next.split(",")]
    app.undo()
    app.undo()
    assert app._step_by_id("S6").next == "S2"


def test_direction_and_undo(app):
    app.set_direction(HORIZONTAL)
    assert app.diagram.direction == HORIZONTAL
    assert app.direction_var.get() == HORIZONTAL
    xs = [app.diagram.nodes[s].x for s in ("S1", "S2")]
    assert xs[1] > xs[0]  # the flow goes right
    app.undo()
    assert app.diagram.direction == VERTICAL
    assert app.direction_var.get() == VERTICAL


def test_hit_testing_follows_zoom(app):
    app.set_zoom(2.0)
    x, y = node_xy(app, "S4")
    click(app, x, y)
    assert app.selected == ("node", "S4")
    assert app.diagram.nodes["S4"].x == pytest.approx(x)  # a plain click doesn't move it


def test_commit_cell_renames_id_and_node(app):
    app._commit_cell(1, "id", "CHK")
    assert app.steps[1].id == "CHK"
    assert "CHK" in app.diagram.nodes and "S2" not in app.diagram.nodes
    assert app._step_by_id("S6").next == "CHK"


def test_delete_selected_node(app):
    click(app, *node_xy(app, "S6"))
    app._delete_selected_item()
    assert "S6" not in [s.id for s in app.steps]
    assert app.selected is None
    app.undo()
    assert "S6" in [s.id for s in app.steps]


# ---------------------------------------------------------------- multi-select
CTRL = 0x4


def select_group(app, *ids):
    click(app, *node_xy(app, ids[0]))
    for sid in ids[1:]:
        click(app, *node_xy(app, sid), state=CTRL)


def test_ctrl_click_builds_and_toggles_selection(app):
    select_group(app, "S2", "S4")
    assert app.selection == {"S2", "S4"}
    assert app.selected == ("node", "S4")
    assert set(app.tree.selection()) == {"1", "3"}
    click(app, *node_xy(app, "S4"), state=CTRL)  # take it out again
    assert app.selection == {"S2"}
    assert app.selected == ("node", "S2")


def test_group_drag_moves_all_and_undoes_in_one_step(app):
    select_group(app, "S2", "S4")
    before = {sid: node_xy(app, sid) for sid in ("S2", "S4", "S3")}
    x, y = before["S2"]
    drag(app, (x, y), (x + 30, y + 20))
    for sid in ("S2", "S4"):
        assert node_xy(app, sid) == pytest.approx((before[sid][0] + 30, before[sid][1] + 20))
        assert app.diagram.nodes[sid].pinned
    assert node_xy(app, "S3") == pytest.approx(before["S3"])
    assert app.selection == {"S2", "S4"}  # dragging keeps the group
    app.undo()
    for sid in ("S2", "S4"):
        assert node_xy(app, sid) == pytest.approx(before[sid])


def test_plain_click_on_group_member_selects_it_alone(app):
    select_group(app, "S2", "S4")
    click(app, *node_xy(app, "S2"))
    assert app.selection == {"S2"}
    assert app.selected == ("node", "S2")


def test_group_nudges_merge(app):
    select_group(app, "S1", "S2")
    x1, x2 = node_xy(app, "S1")[0], node_xy(app, "S2")[0]
    for _ in range(3):
        app._nudge(0, 1, 10)
    assert node_xy(app, "S1")[1] != node_xy(app, "S2")[1]
    app.undo()
    assert app.diagram.nodes["S1"].x == pytest.approx(x1) and app.diagram.nodes["S2"].x == pytest.approx(x2)
    assert not app.diagram.nodes["S1"].pinned


def test_marquee_selects_touched_shapes(app):
    x0, y0, _, _ = app._node_box("S1")
    x1, y1 = node_xy(app, "S2")
    start = (x0 - 150, y0 - 60)
    assert app._owner_at(start[0] * app.zoom, start[1] * app.zoom) is None
    drag(app, start, (x1, y1))
    assert app.selection == {"S1", "S2"}
    assert not app.canvas.find_withtag("marquee")
    # Ctrl + marquee adds to the selection.
    x5, y5 = node_xy(app, "S5")
    bx0, by0, _, _ = app._node_box("S5")
    drag(app, (bx0 - 150, by0), (x5, y5), state=CTRL)
    assert app.selection == {"S1", "S2", "S5"}
    # A plain click on empty space clears it.
    click(app, *start)
    assert app.selection == set() and app.selected is None


def test_group_delete_is_one_undo_step(app):
    select_group(app, "S4", "S5")
    app._delete_selected_item()
    assert [s.id for s in app.steps] == ["S1", "S2", "S3", "S6"]
    assert app.selection == set()
    app.undo()
    assert [s.id for s in app.steps] == ["S1", "S2", "S3", "S4", "S5", "S6"]


def test_group_colour_and_reset(app, monkeypatch):
    from workflowgen import canvas_panel
    monkeypatch.setattr(canvas_panel.colorchooser, "askcolor", lambda **kw: ((255, 0, 0), "#ff0000"))
    select_group(app, "S2", "S6")
    app._pick_node_color("fill")
    assert app.diagram.nodes["S2"].fill == app.diagram.nodes["S6"].fill == "#ff0000"
    assert app.diagram.nodes["S4"].fill is None
    app._reset_node_style()
    assert app.diagram.nodes["S2"].fill is None and app.diagram.nodes["S6"].fill is None
    app.undo()
    app.undo()
    assert app.diagram.nodes["S2"].fill is None


def test_tree_multi_select_selects_shapes(app):
    app.tree.selection_set(["0", "2"])
    app._on_tree_select()
    assert app.selection == {"S1", "S3"}
    assert app.props.cget("text").startswith("2 shapes selected")


def test_marquee_while_something_is_selected(app):
    # Regression: clearing the old selection redrew the canvas and deleted the new rubber band.
    click(app, *node_xy(app, "S4"))
    x0, y0, _, _ = app._node_box("S1")
    x1, y1 = node_xy(app, "S2")
    start = (x0 - 150, y0 - 60)
    app._on_canvas_press(event_at(app, *start))
    assert app.selected is None and app.canvas.find_withtag("marquee")
    app._on_canvas_drag(event_at(app, x1, y1))
    rect = app.canvas.coords("marquee")
    assert rect == pytest.approx([start[0] * app.zoom, start[1] * app.zoom, x1 * app.zoom, y1 * app.zoom])
    app._on_canvas_release(event_at(app, x1, y1))
    assert app.selection == {"S1", "S2"}
    # The same with an arrow selected.
    app._do_connect("S6", "S5", None)
    assert app.selected[0] == "edge"
    drag(app, start, (x1, y1))
    assert app.selection == {"S1", "S2"}


SHIFT = 0x1


def test_shift_click_and_shift_marquee_add_to_selection(app):
    click(app, *node_xy(app, "S2"))
    click(app, *node_xy(app, "S4"), state=SHIFT)
    assert app.selection == {"S2", "S4"}
    assert set(app.tree.selection()) == {"1", "3"}
    click(app, *node_xy(app, "S2"), state=SHIFT)  # Shift+click again takes it out
    assert app.selection == {"S4"}
    # Shift + rubber band adds the boxed shapes.
    x0, y0, _, _ = app._node_box("S1")
    drag(app, (x0 - 150, y0 - 60), node_xy(app, "S1"), state=SHIFT)
    assert app.selection == {"S1", "S4"}
    # Shift+drag on a selected shape moves the group (it doesn't take the shape out).
    before = {sid: node_xy(app, sid) for sid in ("S1", "S4")}
    x, y = before["S4"]
    app._on_canvas_press(event_at(app, x, y))
    for t in (0.5, 1.0):
        app._on_canvas_drag(event_at(app, x + 20 * t, y, SHIFT))
    app._on_canvas_release(event_at(app, x + 20, y, SHIFT))
    assert node_xy(app, "S1")[0] == pytest.approx(before["S1"][0] + 20)
    assert app.selection == {"S1", "S4"}
