"""Save/load the step table as CSV (table only) or JSON (table + diagram adjustments)."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from .diagram import Diagram
from .model import FIELDS, Step, id_prefix, rename_step, unique_id

FORMAT_NAME = "workflowgen"
FORMAT_VERSION = 1

# Accept a few friendly header spellings when importing CSV or pasting.
_ALIASES = {
    "step id": "id", "step_id": "id",
    "step type": "type", "step_type": "type",
    "step name": "name", "step_name": "name", "label": "name",
    "next step": "next", "next_step": "next",
    "align with": "align", "align_with": "align", "aligned with": "align",
    "true": "yes", "false": "no",
    "max tries": "tries", "max_tries": "tries", "trials": "tries", "max trials": "tries",
    "attempts": "tries", "max attempts": "tries", "number of tries": "tries",
    "out of tries": "out", "out_of_tries": "out", "out of trials": "out", "out of attempts": "out",
    "give up": "out", "fail": "out", "failed": "out",
}


def save_table(path: str | Path, steps: list[Step], diagram: Diagram | None = None) -> None:
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS)
            writer.writeheader()
            for step in steps:
                writer.writerow(step.to_dict())
    else:
        data = {"format": FORMAT_NAME, "version": FORMAT_VERSION, "steps": [s.to_dict() for s in steps]}
        if diagram is not None:
            data["diagram"] = diagram.to_dict()
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def rows_to_steps(rows: list[dict]) -> list[Step]:
    """Dict rows (any header spelling) to steps; blank rows skipped, missing IDs filled."""
    steps: list[Step] = []
    for row in rows:
        clean = {}
        for key, value in row.items():
            if key is None:
                continue
            k = key.strip().lower()
            clean[_ALIASES.get(k, k)] = value
        if not any(str(clean.get(f, "") or "").strip() for f in FIELDS):
            continue
        step = Step.from_dict(clean)
        if not step.id:
            step.id = unique_id(steps)
        steps.append(step)
    return steps


def load_table(path: str | Path) -> tuple[list[Step], Diagram | None]:
    """Return the steps and, for JSON files that have one, the saved diagram."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as fh:
            return rows_to_steps(list(csv.DictReader(fh))), None

    data = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = data if isinstance(data, list) else data.get("steps")
    if not isinstance(rows, list):
        raise ValueError("JSON file has no 'steps' list.")
    diagram = None
    if isinstance(data, dict) and isinstance(data.get("diagram"), dict):
        diagram = Diagram.from_dict(data["diagram"])
    return rows_to_steps(rows), diagram


def _header_name(cell: str) -> str | None:
    k = cell.strip().lower().rstrip(" →↔>").strip()
    k = _ALIASES.get(k, k)
    return k if k in FIELDS else None


def parse_pasted_rows(text: str, existing: list[Step]) -> list[Step]:
    """Turn clipboard text (tab-separated from Excel, or CSV) into new steps.

    A first row made of column names is used as the header; otherwise the
    columns are read in ``FIELDS`` order. IDs that are missing or already used
    in ``existing`` get fresh ones, and references inside the pasted block
    follow the rename.
    """
    text = text.strip("\r\n")
    if not text.strip():
        return []
    if "\t" in text:
        delimiter = "\t"
    else:
        try:
            delimiter = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;").delimiter
        except csv.Error:
            delimiter = ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    if not rows:
        return []
    header = [_header_name(c) for c in rows[0]]
    if any(header) and all(h or not c.strip() for h, c in zip(header, rows[0])):
        columns, rows = header, rows[1:]
    else:
        columns = list(FIELDS)

    pasted: list[Step] = []
    for row in rows:
        values = {col: cell for col, cell in zip(columns, row) if col}
        if any(str(v).strip() for v in values.values()):
            pasted.append(Step.from_dict(values))

    taken = {s.id for s in existing}
    for step in pasted:
        if not step.id or step.id in taken:
            new_id = unique_id(existing + pasted, prefix=id_prefix(step.id) or "S")
            if step.id:
                rename_step(pasted, step.id, new_id)
            step.id = new_id
        taken.add(step.id)
    return pasted


def steps_to_tsv(steps: list[Step]) -> str:
    """Tab-separated text with a header row (pastes cleanly into Excel)."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(FIELDS)
    for step in steps:
        writer.writerow([getattr(step, f) for f in FIELDS])
    return out.getvalue()
