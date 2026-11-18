import re

import pytest
from PIL import Image

from workflowgen import export, storage
from workflowgen.diagram import Diagram
from workflowgen.layout import auto_layout, find_back_edges
from workflowgen.model import (CONDITION, END, SEQUENTIAL, START, Step, build_edges, rename_step, sample_steps,
                               validate)
from workflowgen.scene import LineItem, ShapeItem, TextItem, boundary_point, build_scene


def edge_set(steps):
    return {(e.src, e.dst, e.kind) for e in build_edges(steps)}


def test_default_connections_follow_rows():
    steps = sample_steps()
    assert edge_set(steps) == {
        ("S1", "S2", "next"), ("S2", "S3", "next"), ("S3", "S4", "yes"), ("S3", "S6", "no"),
        ("S4", "S5", "next"), ("S6", "S2", "next"),
    }


def test_end_has_no_outgoing_and_unknown_targets_skipped():
    steps = [Step("a", START, next="zzz"), Step("b", END, next="a")]
    assert edge_set(steps) == set()
    issues = validate(steps)
    assert any("'zzz' does not exist" in i for i in issues)
    assert any("end steps have no outgoing" in i for i in issues)


def test_multiple_targets():
    steps = [Step("a", START, next="b, c"), Step("b", END), Step("c", END)]
    assert edge_set(steps) == {("a", "b", "next"), ("a", "c", "next")}


def test_validate_clean_sample_and_problems():
    assert validate(sample_steps()) == []
    issues = validate([Step("x", SEQUENTIAL), Step("x", CONDITION), Step("y", "bogus")])
    text = "\n".join(issues)
    assert "duplicate ID 'x'" in text
    assert "unknown type 'bogus'" in text
    assert "no start step" in text and "no end step" in text
    assert "condition has no 'No' target" in text


def test_rename_updates_references():
    steps = sample_steps()
    rename_step(steps, "S2", "CHECK")
    assert steps[1].id == "CHECK"
    assert steps[5].next == "CHECK"


def test_layout_spine_straight_no_branch_right_loop_detected():
    steps = sample_steps()
    edges = build_edges(steps)
    assert find_back_edges(steps, edges) == {"S6->S2:next"}
    sizes = {s.id: (150, 60) for s in steps}
    pos = auto_layout(steps, edges, sizes)
    # Main path is a straight vertical line, ranks go downward.
    assert pos["S1"][0] == pos["S2"][0] == pos["S3"][0] == pos["S4"][0] == pos["S5"][0]
    ys = [pos[i][1] for i in ("S1", "S2", "S3", "S4", "S5")]
    assert ys == sorted(ys) and len(set(ys)) == 5
    # "No" branch sits to the right of the condition.
    assert pos["S6"][0] > pos["S3"][0]


def test_diagram_sync_keeps_pinned_and_styles():
    steps = sample_steps()
    d = Diagram.generate(steps)
    d.nodes["S4"].x += 500
    d.nodes["S4"].pinned = True
    d.nodes["S2"].fill = "#123456"
    steps.insert(1, Step("NEW", SEQUENTIAL, "Inserted"))
    d.sync(steps)
    assert "NEW" in d.nodes
    pinned_x = d.nodes["S4"].x
    d.sync(steps)
    assert d.nodes["S4"].x == pinned_x
    regenerated = Diagram.generate(steps, previous=d)
    assert regenerated.nodes["S4"].pinned is False
    assert regenerated.nodes["S2"].fill == "#123456"


def test_type_change_uses_new_default_style():
    d = Diagram.generate([Step("a", START), Step("b", END)])
    assert d.nodes["a"].style(START).fill != d.nodes["a"].style(CONDITION).fill


@pytest.mark.parametrize("kind", ["oval", "rect", "diamond"])
def test_boundary_point_on_outline(kind):
    x, y = boundary_point(kind, 0, 0, 100, 50, 300, 300)
    if kind == "oval":
        assert (x / 50) ** 2 + (y / 25) ** 2 == pytest.approx(1)
    elif kind == "diamond":
        assert abs(x) / 50 + abs(y) / 25 == pytest.approx(1)
    else:
        assert max(abs(x) / 50, abs(y) / 25) == pytest.approx(1)


def test_scene_contents():
    steps = sample_steps()
    scene = build_scene(steps, Diagram.generate(steps))
    shapes = [i for i in scene.items if isinstance(i, ShapeItem)]
    lines = [i for i in scene.items if isinstance(i, LineItem)]
    labels = [i for i in scene.items if isinstance(i, TextItem) and i.owner[0] == "edge"]
    assert len(shapes) == 6 and len(lines) == 6
    assert sorted(l.lines[0] for l in labels) == ["No", "Yes"]
    assert {s.kind for s in shapes} == {"oval", "polygon"}


def test_custom_edge_label_and_hidden_label():
    steps = sample_steps()
    d = Diagram.generate(steps)
    d.edge_view("S3->S4:yes").label = "Available"
    d.edge_view("S3->S6:no").label = ""
    labels = [i.lines[0] for i in build_scene(steps, d).items if isinstance(i, TextItem) and i.owner[0] == "edge"]
    assert labels == ["Available"]


@pytest.mark.parametrize("suffix", [".csv", ".json"])
def test_storage_roundtrip(tmp_path, suffix):
    steps = sample_steps()
    d = Diagram.generate(steps)
    d.nodes["S2"].x, d.nodes["S2"].pinned, d.nodes["S2"].fill = 999, True, "#abcdef"
    d.edge_view("S3->S6:no").color = "#ff0000"
    path = tmp_path / f"wf{suffix}"
    storage.save_table(path, steps, d)
    loaded, loaded_d = storage.load_table(path)
    assert loaded == steps
    if suffix == ".csv":
        assert loaded_d is None
    else:
        assert loaded_d.nodes["S2"].x == 999 and loaded_d.nodes["S2"].pinned
        assert loaded_d.nodes["S2"].fill == "#abcdef"
        assert loaded_d.edges["S3->S6:no"].color == "#ff0000"


def test_csv_import_aliases_and_blank_ids(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("﻿Step Type,Step Name\nstart,Begin\n,\nEND,Finish\n", encoding="utf-8")
    steps, _ = storage.load_table(path)
    assert [(s.type, s.name) for s in steps] == [("start", "Begin"), ("end", "Finish")]
    assert all(s.id for s in steps) and steps[0].id != steps[1].id


def test_png_export(tmp_path):
    steps = sample_steps()
    scene = build_scene(steps, Diagram.generate(steps))
    path = tmp_path / "wf.png"
    export.export_png(scene, str(path), scale=1)
    with Image.open(path) as img:
        x0, y0, x1, y1 = scene.bounds()
        assert img.size == (round(x1 - x0 + 2 * export.MARGIN), round(y1 - y0 + 2 * export.MARGIN))
        assert len(img.getcolors(100000)) > 3  # something was drawn


def test_eps_export(tmp_path):
    steps = sample_steps()
    steps[1].name = "Prüfen (stock) \\ ok"
    scene = build_scene(steps, Diagram.generate(steps))
    path = tmp_path / "wf.eps"
    export.export_eps(scene, str(path))
    text = path.read_text(encoding="latin-1")
    assert text.startswith("%!PS-Adobe-3.0 EPSF-3.0")
    assert re.search(r"%%BoundingBox: 0 0 \d+ \d+", text)
    assert "(Pr\\374fen \\(stock\\) \\\\ ok)" in text
    assert text.rstrip().endswith("%%EOF")
    assert text.count("{") == text.count("}")


# ---------------------------------------------------------------- history

from workflowgen.history import History
from workflowgen.model import NO_TARGET, add_connection, freeze_implicit, remove_connection


def test_history_undo_redo_and_merge():
    h = History(limit=3)
    h.push({"v": 0})
    h.push({"v": 1}, merge_key="nudge")
    h.push({"v": 2}, merge_key="nudge")  # merged into previous
    assert h.undo({"v": 3}) == {"v": 1}
    assert h.undo({"v": 1}) == {"v": 0}
    assert h.undo({"v": 0}) is None
    assert h.redo({"v": 0}) == {"v": 1}
    h.push({"v": 9})
    assert not h.can_redo  # new change clears redo
    for i in range(10):
        h.push({"v": i})
    assert len(h._undo) == 3


def test_history_snapshots_are_copies():
    h = History()
    state = {"steps": [{"id": "a"}]}
    h.push(state)
    state["steps"][0]["id"] = "changed"
    assert h.undo({})["steps"][0]["id"] == "a"


# ------------------------------------------------------- connection edits

def test_no_target_sentinel():
    steps = [Step("a", START, next=NO_TARGET), Step("b", END)]
    assert edge_set(steps) == set()
    assert not any("does not exist" in i for i in validate(steps))
    cond = [Step("a", START), Step("c", CONDITION, yes=NO_TARGET, no=NO_TARGET), Step("e", END)]
    assert edge_set(cond) == {("a", "c", "next")}
    assert not any("No' target" in i for i in validate(cond))


def test_add_connection_keeps_implicit_link():
    steps = sample_steps()
    assert add_connection(steps, "S1", "S4") == "next"
    assert steps[0].next == "S2, S4"
    assert add_connection(steps, "S3", "S5", "no") == "no"
    assert steps[2].no == "S6, S5"
    assert add_connection(steps, "S5", "S1") is None  # end step
    assert add_connection(steps, "S1", "missing") is None
    cond = [Step("c", CONDITION, yes=NO_TARGET), Step("x", END), Step("y", END)]
    assert add_connection(cond, "c", "y") == "yes"  # first empty branch


def test_remove_connection():
    steps = sample_steps()
    assert remove_connection(steps, "S1", "S2", "next")
    assert steps[0].next == NO_TARGET and ("S1", "S2", "next") not in edge_set(steps)
    assert remove_connection(steps, "S3", "S6", "no")
    assert steps[2].no == ""
    assert not remove_connection(steps, "S3", "S6", "no")
    steps = [Step("a", START, next="b, c"), Step("b", END), Step("c", END)]
    assert remove_connection(steps, "a", "c", "next") and steps[0].next == "b"


def test_freeze_implicit():
    steps = [Step("a", START), Step("b", SEQUENTIAL)]
    freeze_implicit(steps, 0)
    freeze_implicit(steps, 1)
    assert steps[0].next == "b" and steps[1].next == NO_TARGET
    steps.append(Step("c", END))
    assert edge_set(steps) == {("a", "b", "next")}


# ------------------------------------------------------------------ paste

def test_paste_with_header_and_id_clash():
    pasted = storage.parse_pasted_rows("ID\tType\tName\tNext →\nS2\tsequential\tA\tS9\nS9\tend\tB\t\n",
                                       sample_steps())
    assert [s.name for s in pasted] == ["A", "B"]
    assert pasted[0].id not in {s.id for s in sample_steps()}
    assert pasted[0].next == "S9" and pasted[1].id == "S9"


def test_paste_positional_and_comma():
    pasted = storage.parse_pasted_rows("X1\tstart\tGo\n\tend\tStop", [])
    assert [(s.id, s.type, s.name) for s in pasted][0] == ("X1", "start", "Go")
    assert pasted[1].id and pasted[1].type == "end"
    pasted = storage.parse_pasted_rows("name,type\nHello,condition\n", [])
    assert pasted[0].name == "Hello" and pasted[0].type == "condition"
    assert storage.parse_pasted_rows("   \n", []) == []


def test_tsv_roundtrip():
    steps = sample_steps()
    assert storage.parse_pasted_rows(storage.steps_to_tsv(steps), []) == steps


# ----------------------------------------------------------- more exports

import xml.etree.ElementTree as ET


def _scene():
    steps = sample_steps()
    steps[1].name = "Prüfen <stock> & (ok)"
    return build_scene(steps, Diagram.generate(steps))


def test_svg_export(tmp_path):
    path = tmp_path / "wf.svg"
    export.export_svg(_scene(), str(path))
    root = ET.parse(path).getroot()
    ns = "{http://www.w3.org/2000/svg}"
    assert len(root.findall(f"{ns}ellipse")) == 2
    assert len(root.findall(f"{ns}polyline")) == 6
    texts = [t.text for t in root.findall(f"{ns}text")]
    assert "Prüfen <stock> & (ok)" in texts


def test_pdf_export_structure(tmp_path):
    path = tmp_path / "wf.pdf"
    export.export_pdf(_scene(), str(path))
    data = path.read_bytes()
    assert data.startswith(b"%PDF-1.4") and data.rstrip().endswith(b"%%EOF")
    startxref = int(data[data.rindex(b"startxref") + 9:].split()[0])
    assert data[startxref:startxref + 4] == b"xref"
    entries = data[startxref:].split(b"\n")[3:]
    n = 1
    for line in entries:
        if not line.endswith(b" n "):
            break
        offset = int(line[:10])
        assert data[offset:].startswith(f"{n} 0 obj".encode())
        n += 1
    assert n == 7
    assert rb"(Pr\374fen <stock> & \(ok\))" in data
    length = int(re.search(rb"/Length (\d+)", data).group(1))
    stream_start = data.index(b"stream\n") + 7
    assert data[stream_start + length:stream_start + length + 10] == b"\nendstream"


def test_helvetica_text_width():
    assert export.text_width("Hello", 10) == pytest.approx((722 + 556 + 222 + 222 + 556) / 100)
    assert export.text_width("é", 10) == export.text_width("e", 10)


def test_png_transparent_and_scale(tmp_path):
    scene = _scene()
    path = tmp_path / "t.png"
    export.export_png(scene, str(path), scale=3, transparent=True)
    with Image.open(path) as img:
        assert img.mode == "RGBA" and img.getpixel((0, 0))[3] == 0
        assert img.size == export.png_size(scene, 3)
    assert export.png_size(scene, 2)[0] < export.png_size(scene, 3)[0]


def _loop_line(scene):
    return next(i for i in scene.items if isinstance(i, LineItem) and i.owner == ("edge", "S6->S2:next"))


def test_loop_edge_avoids_shapes():
    from workflowgen.scene import _segment_hits

    steps = sample_steps()
    d = Diagram.generate(steps)
    free = _loop_line(build_scene(steps, d)).points
    # Put an extra shape exactly where the right-hand detour runs.
    steps.append(Step("X", END, "Blocker"))
    d.sync(steps)
    d.nodes["X"].x, d.nodes["X"].y, d.nodes["X"].pinned = free[1][0], d.nodes["S2"].y, True
    pts = _loop_line(build_scene(steps, d)).points
    st = d.nodes["X"].style(END)
    box = (d.nodes["X"].x - st.w / 2, d.nodes["X"].y - st.h / 2, d.nodes["X"].x + st.w / 2, d.nodes["X"].y + st.h / 2)
    assert pts != free
    assert not any(_segment_hits(p, q, box) for p, q in zip(pts, pts[1:]))


# ---------------------------------------------------------------- threads

from pathlib import Path

from workflowgen.layout import THREAD_GAP
from workflowgen.model import id_prefix, last_in_thread, new_thread_prefix, step_threads, unique_id

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def thread_steps():
    steps, _ = storage.load_table(EXAMPLES / "threads.csv")
    return steps


def test_thread_keys_from_id_prefix():
    assert id_prefix("c12") == "c" and id_prefix("S1") == "S" and id_prefix("PACK") is None and id_prefix("7") == ""
    steps = [Step("S1", START), Step("S2"), Step("PACK"), Step("c1"), Step("C2"), Step("X"), Step("d1")]
    assert step_threads(steps) == ["s", "s", "s", "c", "c", "c", "d"]


def test_defaults_stay_inside_thread():
    steps = thread_steps()
    edges = edge_set(steps)
    assert edges == {
        ("S1", "S2", "next"), ("S2", "S3", "yes"), ("S2", "c1", "no"), ("S3", "S4", "next"),
        ("c1", "c2", "next"), ("c2", "S2", "yes"), ("c2", "d1", "no"), ("d1", "S4", "next"),
    }
    # S4 (end) does not run on into c1, and c1 does not need an explicit Next.
    assert validate(steps) == []


def test_last_step_of_thread_without_next_is_reported():
    steps = thread_steps()
    steps[-1].next = ""  # d1 is the only step of thread d
    assert any("'d1': no next step" in i and "thread 'd'" in i for i in validate(steps))
    steps[-1].next = NO_TARGET  # explicit "none" silences it
    assert not any("'d1': no next step" in i for i in validate(steps))


def test_threads_get_their_own_columns():
    steps = thread_steps()
    d = Diagram.generate(steps)
    x = {sid: v.x for sid, v in d.nodes.items()}
    y = {sid: v.y for sid, v in d.nodes.items()}
    assert x["S1"] == x["S2"] == x["S3"] == x["S4"]  # main column stays straight
    assert x["c1"] == x["c2"] > x["S2"]  # thread c: own column to the right
    assert x["d1"] > x["c2"]  # thread d: right of c
    assert y["c1"] > y["S2"]  # branch starts below the condition that leads into it
    w = {sid: d.nodes[sid].style(s.type).w for sid, s in ((s.id, s) for s in steps)}
    assert x["c1"] - w["c1"] / 2 >= x["S2"] + w["S2"] / 2 + THREAD_GAP - 1e-6


def test_unique_id_per_thread_and_new_prefix():
    steps = thread_steps()
    assert unique_id(steps, "c") == "c3"
    assert unique_id(steps, "S") == "S5"
    assert unique_id(steps, "e") == "e1"
    assert new_thread_prefix(steps) == "e"  # s, c, d taken
    assert last_in_thread(steps, "c") == 5


def test_loop_does_not_run_along_other_arrows():
    from workflowgen.scene import _runs_along

    steps = thread_steps()
    scene = build_scene(steps, Diagram.generate(steps))
    lines = {i.owner[1]: i.points for i in scene.items if isinstance(i, LineItem)}
    loop = lines.pop("c2->S2:yes")
    for pts in lines.values():
        for s1, s2 in zip(pts, pts[1:]):
            assert not any(_runs_along(p, q, s1, s2) for p, q in zip(loop, loop[1:]))


def test_paste_clash_keeps_thread_prefix():
    pasted = storage.parse_pasted_rows("id\ttype\tname\nc1\tsequential\tAgain\n", thread_steps())
    assert pasted[0].id == "c3"


# ------------------------------------------------------------- alignment

def align_steps(align_c1_with="S4"):
    return [
        Step("S1", START, "Start"),
        Step("S2", CONDITION, "Check?", no="c1"),
        Step("S3", SEQUENTIAL, "A"),
        Step("S4", SEQUENTIAL, "B"),
        Step("S5", END, "Done"),
        Step("c1", SEQUENTIAL, "Side 1", align=align_c1_with),
        Step("c2", SEQUENTIAL, "Side 2", next="S5"),
    ]


def test_align_puts_steps_on_same_row():
    plain = Diagram.generate(align_steps(""))
    assert plain.nodes["c1"].y != plain.nodes["S4"].y  # c1 would sit level with S3
    d = Diagram.generate(align_steps())
    assert d.nodes["c1"].y == d.nodes["S4"].y
    assert d.nodes["c2"].y > d.nodes["c1"].y  # the rest of the thread moves down with it
    assert d.nodes["S5"].y > d.nodes["c2"].y  # and so does everything after it
    assert validate(align_steps()) == []


def test_align_is_symmetric_and_moves_the_higher_step_down():
    steps = align_steps("")
    steps[2].align = "c2"  # S3 (row 2) with c2 (row 3): S3 moves down
    d = Diagram.generate(steps)
    assert d.nodes["S3"].y == d.nodes["c2"].y
    assert d.nodes["S4"].y > d.nodes["S3"].y


def test_impossible_or_unknown_align_is_reported_and_ignored():
    steps = align_steps("c2")  # c1 -> c2: c2 always comes after c1
    issues = validate(steps)
    assert any("can't align with 'c2'" in i for i in issues)
    d = Diagram.generate(steps)
    assert d.nodes["c2"].y > d.nodes["c1"].y  # layout still works
    assert any("align target 'zz' does not exist" in i for i in validate(align_steps("zz")))
    assert any("cannot align with itself" in i for i in validate(align_steps("c1")))


def test_align_column_survives_rename_csv_and_paste(tmp_path):
    steps = align_steps()
    rename_step(steps, "S4", "S40")
    assert steps[5].align == "S40"
    path = tmp_path / "a.csv"
    storage.save_table(path, steps)
    assert storage.load_table(path)[0] == steps
    pasted = storage.parse_pasted_rows("ID\tName\tAlign with\nq1\tX\tS1\n", [])
    assert pasted[0].align == "S1"


# ----------------------------------------------------------- line breaks

def test_backslash_n_starts_new_line_everywhere(tmp_path):
    from workflowgen.textfit import wrap_text

    assert wrap_text("Check\\nstock", 500, 13) == ["Check", "stock"]
    assert wrap_text("Real\nnewline", 500, 13) == ["Real", "newline"]
    steps = sample_steps()
    steps[1].name = "Check\\nstock\\nlevels"
    scene = build_scene(steps, Diagram.generate(steps))
    text = next(i for i in scene.items if isinstance(i, TextItem) and i.owner == ("node", "S2"))
    assert text.lines == ["Check", "stock", "levels"]
    svg = export.render_svg(scene)
    assert ">Check</text>" in svg and ">levels</text>" in svg and "\\n" not in svg


def test_shapes_grow_to_fit_lines_unless_height_is_set():
    steps = sample_steps()
    steps[2].name = "In\\nstock\\nat\\nall?"  # 4 lines in the condition diamond
    d = Diagram.generate(steps)
    view = d.nodes["S3"]
    assert view.style(CONDITION).h == 90  # type default
    grown = view.style(CONDITION, steps[2].name).h
    assert grown > 90
    shape = next(i for i in build_scene(steps, d).items if isinstance(i, ShapeItem) and i.owner == ("node", "S3"))
    ys = [p[1] for p in shape.points]
    assert max(ys) - min(ys) == pytest.approx(grown)
    view.h = 70  # the user's explicit height wins
    assert view.style(CONDITION, steps[2].name).h == 70


# ---------------------------------------------------------- diagram style

from workflowgen.diagram import DiagramStyle


def styled():
    steps = sample_steps()
    d = Diagram.generate(steps)
    d.style.background = "#102030"
    d.style.font_size = 20
    d.style.text_color = "#ff0000"
    d.style.fills[CONDITION] = "#00ff00"
    d.style.edge_color = "#0000ff"
    d.style.edge_label_size = 16
    return steps, d


def _node_items(scene, sid):
    shape = next(i for i in scene.items if isinstance(i, ShapeItem) and i.owner == ("node", sid))
    text = next(i for i in scene.items if isinstance(i, TextItem) and i.owner == ("node", sid))
    return shape, text


def test_diagram_style_applies_to_all_unless_overridden():
    steps, d = styled()
    d.nodes["S4"].text_color = "#123456"  # per-shape override wins
    d.nodes["S4"].font_size = 9
    scene = build_scene(steps, d)
    assert scene.background == "#102030"
    shape, text = _node_items(scene, "S3")
    assert shape.fill == "#00ff00" and text.color == "#ff0000" and text.size == 20
    _, text4 = _node_items(scene, "S4")
    assert text4.color == "#123456" and text4.size == 9
    d.nodes["S4"].reset_style()  # "Reset style" goes back to the diagram style
    _, text4 = _node_items(build_scene(steps, d), "S4")
    assert text4.color == "#ff0000" and text4.size == 20


def test_arrow_and_label_style():
    steps, d = styled()
    d.edge_view("S3->S6:no").label_size = 22
    d.edge_view("S3->S4:yes").color = "#aa0000"
    scene = build_scene(steps, d)
    lines = {i.owner[1]: i for i in scene.items if isinstance(i, LineItem)}
    labels = {i.owner[1]: i for i in scene.items if isinstance(i, TextItem) and i.owner[0] == "edge"}
    assert lines["S1->S2:next"].color == "#0000ff"
    assert lines["S3->S4:yes"].color == "#aa0000" and labels["S3->S4:yes"].color == "#aa0000"
    assert labels["S3->S4:yes"].size == 16 and labels["S3->S6:no"].size == 22
    assert labels["S3->S6:no"].color == "#0000ff"  # label colour defaults to the arrow colour
    d.style.edge_label_color = "#00aa00"
    labels = {i.owner[1]: i for i in build_scene(steps, d).items if isinstance(i, TextItem) and i.owner[0] == "edge"}
    assert labels["S3->S6:no"].color == "#00aa00"
    assert labels["S3->S4:yes"].color == "#aa0000"  # the arrow's own colour still wins


def test_font_size_per_step_type():
    steps, d = styled()  # general font size 20
    d.style.font_sizes[CONDITION] = 11
    scene = build_scene(steps, d)
    assert _node_items(scene, "S3")[1].size == 11  # condition
    assert _node_items(scene, "S2")[1].size == 20  # sequential: general size
    d.nodes["S3"].font_size = 30  # a shape's own size still wins
    assert _node_items(build_scene(steps, d), "S3")[1].size == 30
    restored = DiagramStyle.from_dict(d.style.to_dict())
    assert restored.font_sizes == {CONDITION: 11} and restored.font_size_for(END) == 20


def test_labels_sit_next_to_their_own_arrow_start():
    steps, _ = storage.load_table(EXAMPLES / "threads_align.csv")
    d = Diagram.generate(steps)
    scene = build_scene(steps, d)
    lines = {i.owner[1]: i for i in scene.items if isinstance(i, LineItem)}
    for label in (i for i in scene.items if isinstance(i, TextItem) and i.owner[0] == "edge"):
        start = lines[label.owner[1]].points[0]
        assert abs(label.x - start[0]) < 40, label.owner  # close to where its arrow leaves the shape
        # ... and not on top of any other arrow's vertical segment
        for key, line in lines.items():
            if key == label.owner[1]:
                continue
            for (ax, ay), (bx, by) in zip(line.points, line.points[1:]):
                if abs(ax - bx) < 0.5 and min(ay, by) <= label.y <= max(ay, by):
                    assert abs(label.x - ax) > 12, (label.owner, key)


def test_bigger_default_font_grows_shapes():
    steps = sample_steps()
    steps[1].name = "A rather long step name that needs wrapping"
    d = Diagram.generate(steps)
    h_small = d.node_style(d.nodes["S2"], steps[1]).h
    d.style.font_size = 24
    assert d.node_style(d.nodes["S2"], steps[1]).h > h_small


def test_style_saved_in_json_and_old_files_get_defaults(tmp_path):
    steps, d = styled()
    path = tmp_path / "s.json"
    storage.save_table(path, steps, d)
    _, loaded = storage.load_table(path)
    assert loaded.style == d.style
    old = Diagram.from_dict({"nodes": {}, "edges": {}})
    assert old.style == DiagramStyle()
    partial = DiagramStyle.from_dict({"fills": {"end": "#000000"}, "unknown": 1})
    assert partial.fills["end"] == "#000000" and partial.fills["start"] == DiagramStyle().fills["start"]
    assert Diagram.generate(steps, previous=d).style == d.style  # re-layout keeps the style


def test_background_in_every_export(tmp_path):
    steps, d = styled()
    scene = build_scene(steps, d)
    img = export.render_png(scene, scale=1)
    assert img.getpixel((1, 1)) == (0x10, 0x20, 0x30)
    assert export.render_png(scene, scale=1, background=None).getpixel((1, 1))[3] == 0
    assert 'fill="#102030"' in export.render_svg(scene)
    assert "0.0627 0.1255 0.1882 rg 0 0" in export.render_pdf(scene).decode("latin-1")
    eps = export.render_eps(scene)
    assert "0.0627 0.1255 0.1882 setrgbcolor newpath 0 0 moveto" in eps


# ---------------------------------------------------------------- loops

from workflowgen.model import LOOP, add_connection, default_edge_label, display_text, outgoing_targets


def retry_steps():
    return [
        Step("S1", START, "Order received"),
        Step("S2", SEQUENTIAL, "Charge card"),
        Step("S3", LOOP, "Payment accepted?", out="S6", tries="3"),
        Step("S4", SEQUENTIAL, "Ship order"),
        Step("S5", END, "Done"),
        Step("S6", END, "Cancel order"),
    ]


def test_loop_yes_goes_on_no_retries_previous_row():
    steps = retry_steps()
    assert dict(outgoing_targets(steps, 2)) == {"yes": ["S4"], "no": ["S2"], "out": ["S6"]}
    assert validate(steps) == []
    assert ("S3", "S2", "no") in edge_set(steps)
    # The retry arrow closes a loop, so the layout keeps the main line straight.
    assert "S3->S2:no" in find_back_edges(steps, build_edges(steps))
    # Several steps can be repeated: No points at the first of them.
    steps[2].no = "S1"
    assert ("S3", "S1", "no") in edge_set(steps) and ("S3", "S2", "no") not in edge_set(steps)


def test_loop_labels_and_text_show_the_tries():
    steps = retry_steps()
    loop = steps[2]
    assert display_text(loop) == "Payment accepted?\n(max 3 tries)"
    assert [default_edge_label(k, loop) for k in ("yes", "no", "out")] == ["Yes", "No", "Out of tries"]
    scene = build_scene(steps, Diagram.generate(steps))
    texts = {tuple(t.lines) for t in scene.items if isinstance(t, TextItem)}
    assert ("No",) in texts and ("Out of tries",) in texts
    assert ("(max 3 tries)",) not in texts and any("(max 3 tries)" in t for t in texts)
    hexagon = next(i for i in scene.items if isinstance(i, ShapeItem) and i.owner == ("node", "S3"))
    assert len(hexagon.points) == 6


def test_loop_validation():
    steps = retry_steps()
    steps[2].tries = "zero"
    assert any("whole number" in i for i in validate(steps))
    steps[2].tries = "3"
    steps[2].out = ""
    assert any("tries are used up" in i for i in validate(steps))
    steps[2].tries = ""
    steps[2].out = "S6"
    assert any("only used when Tries is set" in i for i in validate(steps))
    steps[1].tries = "2"
    steps[1].out = "S6"
    issues = validate(steps)
    assert any("tries are only used by loop steps" in i for i in issues)
    assert any("out-of-tries targets are only used by loop steps" in i for i in issues)
    steps[2].next = "S5"
    assert any("loops don't use Next" in i for i in validate(steps))
    assert ("S3", "S5", "next") not in edge_set(steps)
    steps[2].next = ""
    steps[1].type = START  # the row above is a start step, so a blank No has nothing to retry
    assert any("nothing to repeat" in i for i in validate(steps))


def test_hexagon_boundary_point():
    p = boundary_point("hexagon", 0, 0, 100, 40, 500, 0)
    assert p == pytest.approx((50, 0))
    p = boundary_point("hexagon", 0, 0, 100, 40, 0, -500)
    assert p == pytest.approx((0, -20))


def test_loop_connections_and_tries_column_roundtrip(tmp_path):
    steps = retry_steps()
    assert add_connection(steps, "S3", "S1", "no") == "no"
    assert steps[2].no == "S2, S1"
    path = tmp_path / "loop.csv"
    storage.save_table(path, steps)
    loaded, _ = storage.load_table(path)
    assert loaded[2].tries == "3" and loaded[2].type == LOOP
    assert loaded[2].out == "S6"
    pasted = storage.parse_pasted_rows("id\ttype\tname\tmax tries\tout of tries\nL1\tloop\tOK?\t5\tS9", [])
    assert (pasted[0].tries, pasted[0].out) == ("5", "S9")


def test_out_of_tries_column_and_old_files():
    steps = retry_steps()
    assert ("S3", "S6", "out") in edge_set(steps)
    assert add_connection(steps, "S3", "S4", "out") == "out" and steps[2].out == "S6, S4"
    from workflowgen.model import remove_connection
    assert remove_connection(steps, "S3", "S4", "out") and steps[2].out == "S6"
    rename_step(steps, "S6", "FAIL")
    assert steps[2].out == "FAIL"
    # Earlier files kept a loop's retry target in "next"; only loops move it to "no".
    old = Step.from_dict({"id": "L", "type": "loop", "name": "OK?", "next": "X", "tries": "2", "out": "Y"})
    assert (old.next, old.no, old.out) == ("", "X", "Y")
    assert Step.from_dict({"id": "C", "type": "sequential", "next": "X"}).next == "X"


# ---------------------------------------------------------------- horizontal layout

from workflowgen.diagram import HORIZONTAL, VERTICAL


def test_horizontal_layout_runs_left_to_right():
    steps = sample_steps()
    d = Diagram()
    d.direction = HORIZONTAL
    d.sync(steps, relayout_all=True)
    n = d.nodes
    # Main line on one row, flowing right; the "No" branch goes below instead of to the right.
    assert n["S1"].y == n["S2"].y == n["S3"].y == n["S4"].y == n["S5"].y
    assert n["S1"].x < n["S2"].x < n["S3"].x < n["S4"].x < n["S5"].x
    assert n["S6"].y > n["S3"].y
    # Arrows on the main line are straight horizontal lines between the shapes.
    scene = build_scene(steps, d)
    line = next(i for i in scene.items if isinstance(i, LineItem) and i.owner == ("edge", "S1->S2:next"))
    assert line.points[0][1] == line.points[-1][1] == n["S1"].y
    assert line.points[0][0] < line.points[-1][0]
    # The loop back (S6 -> S2) avoids every other shape.
    from workflowgen.scene import _segment_hits
    loop = next(i for i in scene.items if isinstance(i, LineItem) and i.owner == ("edge", "S6->S2:next"))
    for sid in ("S3", "S4", "S5"):
        st = d.node_style(n[sid], next(s for s in steps if s.id == sid))
        box = (n[sid].x - st.w / 2, n[sid].y - st.h / 2, n[sid].x + st.w / 2, n[sid].y + st.h / 2)
        assert not any(_segment_hits(p, q, box) for p, q in zip(loop.points, loop.points[1:]))


def test_threads_stack_below_each_other_when_horizontal():
    steps = thread_steps()
    d = Diagram()
    d.direction = HORIZONTAL
    d.sync(steps, relayout_all=True)
    main = [d.nodes[s.id].y for s in steps if s.id.startswith("S")]
    others = [d.nodes[s.id].y for s in steps if not s.id.startswith("S")]
    assert min(others) > max(main)


def test_direction_saved_and_kept_by_generate(tmp_path):
    steps = sample_steps()
    d = Diagram.generate(steps)
    assert d.direction == VERTICAL
    d.direction = HORIZONTAL
    assert Diagram.generate(steps, previous=d).direction == HORIZONTAL
    path = tmp_path / "h.json"
    storage.save_table(path, steps, d)
    assert storage.load_table(path)[1].direction == HORIZONTAL
    assert Diagram.from_dict({"nodes": {}}).direction == VERTICAL  # older files


def test_label_of_upward_arrow_sits_above_its_start():
    steps = retry_steps()
    d = Diagram()
    d.direction = HORIZONTAL
    d.sync(steps, relayout_all=True)
    scene = build_scene(steps, d)
    line = next(i for i in scene.items if isinstance(i, LineItem) and i.owner == ("edge", "S3->S2:no"))
    label = next(i for i in scene.items if isinstance(i, TextItem) and i.owner == ("edge", "S3->S2:no"))
    (x0, y0), (x1, y1) = line.points[:2]
    assert y1 < y0 and label.y < y0  # leaves upwards, label above the shape edge


# ---------------------------------------------------------------- fine-tuned arrows

from workflowgen.scene import apply_bends, route_signature


def test_apply_bends_shifts_segments_and_keeps_ends():
    pts = [(0, 0), (0, 50), (100, 50), (100, 100)]  # down, across, down
    assert route_signature(pts) == "vhv"
    moved, handles = apply_bends(pts, [0, 20, 0])  # middle segment 20 lower
    assert moved == [(0, 0), (0, 70), (100, 70), (100, 100)]
    assert [(i, d) for i, _, _, d in handles] == [(0, "v"), (1, "h"), (2, "v")]
    assert handles[1][1:3] == (50, 70)
    # An end segment shifted sideways gets a short jog so it still leaves its shape.
    moved, _ = apply_bends(pts, [10, 0, 0])
    assert moved[0] == (0, 0) and moved[1] == (0, 15) and moved[2] == (10, 15) and moved[-1] == (100, 100)
    for (x0, y0), (x1, y1) in zip(moved, moved[1:]):
        assert x0 == x1 or y0 == y1  # stays orthogonal
    # A straight arrow can be pushed aside too.
    moved, _ = apply_bends([(0, 0), (0, 100)], [25])
    assert moved == [(0, 0), (0, 15), (25, 15), (25, 85), (0, 85), (0, 100)]
    assert route_signature([(0, 0), (30, 40)]) == "" and apply_bends([(0, 0), (30, 40)], [5])[1] == []


def test_edge_adjustment_applies_only_to_matching_route(tmp_path):
    steps = sample_steps()
    d = Diagram.generate(steps)
    key = "S6->S2:next"

    def loop_line():
        return next(i for i in build_scene(steps, d).items if isinstance(i, LineItem) and i.owner == ("edge", key))

    auto = loop_line()
    view = d.edge_view(key)
    view.bends, view.route = [0.0, 40.0, 0.0], auto.route
    view.label_dx = 5
    assert loop_line().points[1][0] == auto.points[1][0] + 40
    # Saved and loaded with the diagram; survives sync (not a default view any more).
    d.sync(steps)
    path = tmp_path / "a.json"
    storage.save_table(path, steps, d)
    loaded = storage.load_table(path)[1].edges[key]
    assert (loaded.bends, loaded.route, loaded.label_dx) == ([0.0, 40.0, 0.0], auto.route, 5)
    # If the automatic route changes shape, the stale adjustment is ignored instead of bending it oddly.
    view.route = "hv"
    assert loop_line().points == auto.points
    # Generate (fresh layout) resets paths but keeps labels and colours.
    view.route, view.color = auto.route, "#ff0000"
    fresh = Diagram.generate(steps, previous=d).edges[key]
    assert not fresh.has_adjusted_path() and fresh.color == "#ff0000"


# ---------------------------------------------------------------- spacing

from workflowgen.diagram import DiagramStyle


def _gap_below(d, steps, a, b):
    sa = d.node_style(d.nodes[a], next(s for s in steps if s.id == a))
    sb = d.node_style(d.nodes[b], next(s for s in steps if s.id == b))
    return (d.nodes[b].y - sb.h / 2) - (d.nodes[a].y + sa.h / 2)


def test_spacing_from_diagram_style():
    steps = sample_steps()
    d = Diagram.generate(steps)
    assert _gap_below(d, steps, "S1", "S2") == pytest.approx(55)
    d.style.step_gap, d.style.branch_gap = 100, 120
    d.sync(steps)
    assert _gap_below(d, steps, "S1", "S2") == pytest.approx(100)
    # The "No" branch sits branch_gap to the right of its condition.
    s3 = d.node_style(d.nodes["S3"], steps[2])
    s6 = d.node_style(d.nodes["S6"], steps[5])
    assert (d.nodes["S6"].x - s6.w / 2) - (d.nodes["S3"].x + s3.w / 2) == pytest.approx(120)


def test_step_gap_is_along_the_flow_when_horizontal():
    steps = sample_steps()
    d = Diagram()
    d.direction = HORIZONTAL
    d.style.step_gap = 80
    d.sync(steps, relayout_all=True)
    s1, s2 = d.node_style(d.nodes["S1"], steps[0]), d.node_style(d.nodes["S2"], steps[1])
    assert (d.nodes["S2"].x - s2.w / 2) - (d.nodes["S1"].x + s1.w / 2) == pytest.approx(80)


def test_thread_and_loop_gap():
    steps = thread_steps()
    d = Diagram.generate(steps)
    d.style.thread_gap = 200
    d.sync(steps)
    w = {s.id: d.node_style(d.nodes[s.id], s).w for s in steps}
    main_right = max(d.nodes[s.id].x + w[s.id] / 2 for s in steps if s.id.startswith("S"))
    other_left = min(d.nodes[s.id].x - w[s.id] / 2 for s in steps if not s.id.startswith("S"))
    assert other_left - main_right == pytest.approx(200)

    steps = sample_steps()
    d = Diagram.generate(steps)
    near = _loop_line(build_scene(steps, d)).points[1][0]
    d.style.loop_gap = 60
    assert _loop_line(build_scene(steps, d)).points[1][0] == pytest.approx(near + 30)


def test_spacing_saved_and_old_files_get_defaults(tmp_path):
    steps = sample_steps()
    d = Diagram.generate(steps)
    d.style.step_gap, d.style.loop_gap = 70, 45
    path = tmp_path / "s.json"
    storage.save_table(path, steps, d)
    loaded = storage.load_table(path)[1].style
    assert (loaded.step_gap, loaded.loop_gap) == (70, 45)
    old = DiagramStyle.from_dict({"background": "#ffffff"})
    assert (old.step_gap, old.branch_gap, old.thread_gap, old.loop_gap) == (55, 50, 90, 30)
