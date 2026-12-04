import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from workflowgen import storage
from workflowgen.cli import build_diagram, main
from workflowgen.diagram import Diagram

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
MAGIC = {"png": b"\x89PNG", "svg": b"<svg", "pdf": b"%PDF", "eps": b"%!PS"}


@pytest.mark.parametrize("fmt", sorted(MAGIC))
@pytest.mark.parametrize("example", ["order_process.csv", "retry_loop.csv", "threads.csv", "threads_align.csv"])
def test_export_every_format(tmp_path, example, fmt):
    out = tmp_path / f"out.{fmt}"
    assert main([str(EXAMPLES / example), "-o", str(out)]) == 0
    data = out.read_bytes()
    assert MAGIC[fmt] in data[:200]


def test_format_option_overrides_suffix(tmp_path):
    out = tmp_path / "diagram.out"
    assert main([str(EXAMPLES / "order_process.csv"), "-o", str(out), "--format", "svg"]) == 0
    assert b"<svg" in out.read_bytes()[:200]


def test_png_options(tmp_path):
    out1, out2 = tmp_path / "a.png", tmp_path / "b.png"
    assert main([str(EXAMPLES / "order_process.csv"), "-o", str(out1), "--scale", "1"]) == 0
    assert main([str(EXAMPLES / "order_process.csv"), "-o", str(out2), "--scale", "2", "--transparent"]) == 0
    a, b = Image.open(out1), Image.open(out2)
    assert b.width == pytest.approx(2 * a.width, abs=2)
    assert b.mode == "RGBA" and b.getpixel((0, 0))[3] == 0


def test_direction(tmp_path):
    linear = tmp_path / "linear.csv"
    linear.write_text("id,type,name\nS1,start,Begin\nS2,sequential,Work\nS3,sequential,More work\nS4,end,Done\n",
                      encoding="utf-8")
    tall, wide = tmp_path / "tall.png", tmp_path / "wide.png"
    assert main([str(linear), "-o", str(tall)]) == 0
    assert main([str(linear), "-o", str(wide), "--direction", "horizontal"]) == 0
    t, w = Image.open(tall), Image.open(wide)
    assert t.height > t.width
    assert w.width > w.height


def test_json_keeps_pinned_positions_unless_relayout(tmp_path):
    steps, _ = storage.load_table(EXAMPLES / "order_process.csv")
    diagram = Diagram.generate(steps)
    sid = steps[1].id
    diagram.nodes[sid].x += 500
    diagram.nodes[sid].pinned = True
    saved = tmp_path / "flow.json"
    storage.save_table(saved, steps, diagram)
    kept, fresh = tmp_path / "kept.svg", tmp_path / "fresh.svg"
    assert main([str(saved), "-o", str(kept)]) == 0
    assert main([str(saved), "-o", str(fresh), "--relayout"]) == 0
    # The moved shape makes the kept drawing much wider than the fresh layout.
    width = lambda p: float(p.read_text(encoding="utf-8").split('width="', 1)[1].split('"', 1)[0])
    assert width(kept) > width(fresh) + 200
    moved_x = diagram.nodes[sid].x
    steps2, loaded = storage.load_table(saved)
    assert build_diagram(steps2, loaded).nodes[sid].x == pytest.approx(moved_x)
    steps3, loaded = storage.load_table(saved)
    assert build_diagram(steps3, loaded, relayout=True).nodes[sid].x != pytest.approx(moved_x)


def test_check(tmp_path, capsys):
    assert main([str(EXAMPLES / "order_process.csv"), "--check"]) == 0
    assert "No problems found" in capsys.readouterr().out
    broken = tmp_path / "broken.csv"
    broken.write_text("id,type,name,next\nS1,start,Begin,ZZ\nS2,end,Done,\n", encoding="utf-8")
    assert main([str(broken), "--check"]) == 1
    assert "ZZ" in capsys.readouterr().out
    out = tmp_path / "broken.png"
    assert main([str(broken), "-o", str(out), "--strict"]) == 1
    assert not out.exists()
    assert main([str(broken), "-o", str(out)]) == 0  # without --strict: warnings only
    assert "warning:" in capsys.readouterr().err and out.exists()


def test_errors(tmp_path, capsys):
    assert main([str(tmp_path / "missing.csv"), "-o", str(tmp_path / "x.png")]) == 2
    assert main([str(EXAMPLES / "order_process.csv"), "-o", str(tmp_path / "x.gif")]) == 2
    assert main([str(EXAMPLES / "order_process.csv")]) == 2  # no -o
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert main([str(bad), "-o", str(tmp_path / "x.png")]) == 2
    assert capsys.readouterr().err.count("workflowgen: error:") == 4


def test_python_m_entry_point(tmp_path):
    out = tmp_path / "out.svg"
    result = subprocess.run([sys.executable, "-m", "workflowgen", str(EXAMPLES / "retry_loop.csv"), "-o", str(out)],
                            capture_output=True, text=True, cwd=Path(__file__).resolve().parent.parent, timeout=60)
    assert result.returncode == 0, result.stderr
    assert out.exists() and "Wrote" in result.stdout
