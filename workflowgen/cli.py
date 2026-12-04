"""Command line: export a step table as PNG, SVG, PDF or EPS without opening the GUI (no Tk needed)."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import export, storage
from .diagram import HORIZONTAL, VERTICAL, Diagram
from .model import validate
from .scene import build_scene

FORMATS = ("png", "svg", "pdf", "eps")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m workflowgen",
        description="Export a workflow table (CSV or JSON) as a diagram. Without arguments the GUI starts.",
        epilog="JSON files saved by the app keep their hand-made adjustments unless --relayout is given.")
    p.add_argument("input", help="table file: .csv or .json")
    p.add_argument("-o", "--output", help="output file (.png, .svg, .pdf or .eps)")
    p.add_argument("-f", "--format", choices=FORMATS, help="output format (default: from the output file suffix)")
    p.add_argument("--direction", choices=(VERTICAL, HORIZONTAL),
                   help="flow top to bottom (vertical) or left to right (horizontal); re-places every shape")
    p.add_argument("--relayout", action="store_true",
                   help="ignore saved shape positions and arrow paths (styles are kept), like F5 in the app")
    p.add_argument("--scale", type=int, choices=(1, 2, 3, 4), default=2, help="PNG scale (default 2)")
    p.add_argument("--transparent", action="store_true", help="PNG with a transparent background")
    p.add_argument("--check", action="store_true",
                   help="only check the table: print the problems, exit 1 if there are any")
    p.add_argument("--strict", action="store_true", help="don't export if the checks find problems (exit 1)")
    return p


def _error(message: str) -> int:
    print(f"workflowgen: error: {message}", file=sys.stderr)
    return 2


def build_diagram(steps, diagram: Diagram | None, direction: str | None = None, relayout: bool = False) -> Diagram:
    """The diagram to draw: the saved one brought up to date, or a fresh layout."""
    if diagram is None or relayout:
        base = diagram or Diagram()
        if direction:
            base.direction = direction
        return Diagram.generate(steps, previous=base)
    if direction and direction != diagram.direction:
        diagram.direction = direction
        diagram.sync(steps, relayout_all=True)  # positions from the other direction make no sense
    else:
        diagram.sync(steps)
    return diagram


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    source = Path(args.input)
    if not source.is_file():
        return _error(f"no such file: {source}")
    try:
        steps, diagram = storage.load_table(source)
    except Exception as exc:  # noqa: BLE001 - any parse error is reported the same way
        return _error(f"could not read {source}: {exc}")

    problems = validate(steps)
    if args.check:
        for problem in problems:
            print(problem)
        if not problems:
            print("No problems found.")
        return 1 if problems else 0

    if not args.output:
        return _error("give an output file with -o (or use --check)")
    out = Path(args.output)
    fmt = args.format or out.suffix.lower().lstrip(".")
    if fmt not in FORMATS:
        return _error(f"unknown output format '{fmt or out.name}': use .png, .svg, .pdf or .eps, or --format")
    if not steps:
        return _error(f"{source} has no steps")
    for problem in problems:
        print(f"warning: {problem}", file=sys.stderr)
    if problems and args.strict:
        print(f"workflowgen: not exported: {len(problems)} problem(s) found (--strict)", file=sys.stderr)
        return 1

    diagram = build_diagram(steps, diagram, args.direction, args.relayout)
    scene = build_scene(steps, diagram)
    try:
        if fmt == "png":
            export.export_png(scene, str(out), scale=args.scale, transparent=args.transparent)
        else:
            export.EXPORTERS[fmt](scene, str(out), title=source.stem)
    except OSError as exc:
        return _error(f"could not write {out}: {exc}")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
