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


@pytest.fixture
def app(tk_root):
    window = tk.Toplevel(tk_root)
    window.withdraw()
    application = WorkflowApp(window)
    window.update()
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
