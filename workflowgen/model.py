"""Workflow table model: steps, step types, connections and validation."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass

START = "start"
END = "end"
SEQUENTIAL = "sequential"
CONDITION = "condition"
LOOP = "loop"
STEP_TYPES = (START, END, SEQUENTIAL, CONDITION, LOOP)

# Column order used by the table, CSV files and JSON files. New columns go at
# the end, so pasted rows without a header keep their meaning.
FIELDS = ("id", "type", "name", "next", "yes", "no", "align", "tries", "out")

# Columns that hold target step IDs (they double as the edge kinds).
TARGET_FIELDS = ("next", "yes", "no", "out")

# Target value meaning "explicitly no connection" (blank means "the following row").
NO_TARGET = "-"


@dataclass
class Step:
    """One row of the workflow table.

    Connections reference other steps by ``id`` (comma-separated for several):
      * start / sequential use ``next``; blank means "the following row of the
        same thread" (see ``step_threads``), ``-`` means none.
      * condition uses ``yes`` (blank = following row of the thread) and ``no`` (blank = none).
      * loop checks a condition (its name) after the steps it repeats, at most
        ``tries`` times (blank = no limit): ``yes`` = condition met, go on
        (blank = following row), ``no`` = not met, retry from this step (blank =
        the previous row of the thread), ``out`` = the tries are used up, the
        exception path (blank = none). Loops don't use ``next``.
      * end has no outgoing connections.
    """

    id: str
    type: str = SEQUENTIAL
    name: str = ""
    next: str = ""
    yes: str = ""
    no: str = ""
    align: str = ""  # ID of a step (usually in another thread) to put on the same row of the diagram
    tries: str = ""  # loop steps: maximum number of tries (blank = until the condition is met)
    out: str = ""  # loop steps: where to go when the tries are used up

    @classmethod
    def from_dict(cls, data: dict) -> "Step":
        values = {f: str(data.get(f, "") or "").strip() for f in FIELDS}
        values["type"] = values["type"].lower() or SEQUENTIAL
        if values["type"] == LOOP and values["next"] and not values["no"]:
            # Earlier files kept a loop's retry target in "next"; it is "no" now.
            values["no"], values["next"] = values["next"], ""
        return cls(**values)

    def to_dict(self) -> dict:
        return asdict(self)


def split_targets(text: str) -> list[str]:
    """Target IDs in a cell; the ``-`` sentinel is dropped."""
    return [t.strip() for t in text.split(",") if t.strip() and t.strip() != NO_TARGET]


def _field_targets(text: str, default: list[str]) -> list[str]:
    if text.strip() == NO_TARGET:
        return []
    return split_targets(text) or default


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    kind: str  # "next" | "yes" | "no" | "out"

    @property
    def key(self) -> str:
        return edge_key(self.src, self.dst, self.kind)

    @property
    def default_label(self) -> str:
        return {"yes": "Yes", "no": "No"}.get(self.kind, "")


def default_edge_label(kind: str, step: "Step | None" = None) -> str:
    """Label an arrow gets unless the user set one; loops name their three exits."""
    if step is not None and step.type == LOOP:
        return {"yes": "Yes", "no": "No", "out": "Out of tries"}.get(kind, "")
    return {"yes": "Yes", "no": "No"}.get(kind, "")


def loop_tries(step: "Step") -> int | None:
    """The loop's maximum number of tries; None if blank or not a positive whole number."""
    try:
        value = int(step.tries.strip())
    except ValueError:
        return None
    return value if value > 0 else None


def display_text(step: "Step") -> str:
    """Text drawn in the step's shape: the name, plus the try limit for loops."""
    text = step.name or step.id
    tries = loop_tries(step) if step.type == LOOP else None
    if tries:
        text += f"\n(max {tries} {'try' if tries == 1 else 'tries'})"
    return text


def edge_key(src: str, dst: str, kind: str) -> str:
    return f"{src}->{dst}:{kind}"


def parse_edge_key(key: str) -> tuple[str, str, str]:
    ends, kind = key.rsplit(":", 1)
    src, dst = ends.split("->", 1)
    return src, dst, kind


# ------------------------------------------------------------------ threads
#
# A thread is a sequence of steps whose IDs share a prefix before a trailing
# number: S1, S2, S3 form thread "s"; c1, c2 form thread "c"; d1 is thread "d".
# A blank Next/Yes means "the next row *of the same thread*", so several
# threads can live in one table without leaking into each other. IDs without a
# trailing number (e.g. "PACK") stay in the thread of the row above them.

_THREAD_RE = re.compile(r"^(.*?)(\d+)$")


def id_prefix(step_id: str) -> str | None:
    """Prefix before the trailing number, case kept ("c12" -> "c"); None if no number."""
    match = _THREAD_RE.match(step_id.strip())
    return match.group(1) if match else None


def step_threads(steps: list[Step]) -> list[str]:
    """Thread key (lower-case prefix) for each row."""
    threads: list[str] = []
    current: str | None = None
    for step in steps:
        prefix = id_prefix(step.id)
        if prefix is None:
            prefix = current if current is not None else step.id
        current = prefix.lower()
        threads.append(current)
    return threads


def thread_label(key: str) -> str:
    return key or "(numbers)"


def main_thread(steps: list[Step], threads: list[str] | None = None) -> str | None:
    """Thread of the first start step (or of the first row)."""
    if not steps:
        return None
    threads = threads or step_threads(steps)
    for step, thread in zip(steps, threads):
        if step.type == START:
            return thread
    return threads[0]


def following_in_thread(steps: list[Step], index: int, threads: list[str] | None = None) -> str | None:
    """ID of the next row in the same thread (None if none, or if it is a start step)."""
    threads = threads or step_threads(steps)
    for j in range(index + 1, len(steps)):
        if threads[j] == threads[index]:
            return steps[j].id if steps[j].type != START else None
    return None


def previous_in_thread(steps: list[Step], index: int, threads: list[str] | None = None) -> str | None:
    """ID of the row before in the same thread (None if none, or if it is a start step)."""
    threads = threads or step_threads(steps)
    for j in range(index - 1, -1, -1):
        if threads[j] == threads[index]:
            return steps[j].id if steps[j].type != START else None
    return None


def last_in_thread(steps: list[Step], thread: str) -> int | None:
    threads = step_threads(steps)
    found = None
    for i, t in enumerate(threads):
        if t == thread:
            found = i
    return found


def outgoing_targets(steps: list[Step], index: int,
                     threads: list[str] | None = None) -> list[tuple[str, list[str]]]:
    """Return ``[(kind, [target ids])]`` for the step at ``index``, defaults applied."""
    step = steps[index]
    following = following_in_thread(steps, index, threads)
    default = [following] if following else []
    if step.type == END:
        return []
    if step.type == CONDITION:
        return [("yes", _field_targets(step.yes, default)), ("no", _field_targets(step.no, []))]
    if step.type == LOOP:
        previous = previous_in_thread(steps, index, threads)
        return [("yes", _field_targets(step.yes, default)),
                ("no", _field_targets(step.no, [previous] if previous else [])),
                ("out", _field_targets(step.out, []))]
    return [("next", _field_targets(step.next, default))]


def build_edges(steps: list[Step]) -> list[Edge]:
    """All connections between existing steps (unknown targets are skipped)."""
    ids = {s.id for s in steps if s.id}
    threads = step_threads(steps)
    edges: list[Edge] = []
    seen: set[str] = set()
    for i, step in enumerate(steps):
        if not step.id:
            continue
        for kind, targets in outgoing_targets(steps, i, threads):
            for target in targets:
                edge = Edge(step.id, target, kind)
                if target in ids and edge.key not in seen:
                    seen.add(edge.key)
                    edges.append(edge)
    return edges


def validate(steps: list[Step]) -> list[str]:
    """Human-readable problems with the table (empty list = all good)."""
    issues: list[str] = []
    ids: dict[str, int] = {}
    for row, step in enumerate(steps, start=1):
        if not step.id:
            issues.append(f"Row {row}: step has no ID.")
        elif step.id in ids:
            issues.append(f"Row {row}: duplicate ID '{step.id}' (also row {ids[step.id]}).")
        else:
            ids[step.id] = row
        if step.type not in STEP_TYPES:
            issues.append(f"Row {row}: unknown type '{step.type}' (use {', '.join(STEP_TYPES)}).")

    threads = step_threads(steps)
    for row, step in enumerate(steps, start=1):
        label = step.id or f"row {row}"
        if step.type in (START, SEQUENTIAL) and not step.next.strip() and step.id \
                and following_in_thread(steps, row - 1, threads) is None:
            issues.append(f"'{label}': no next step (it is the last step of thread "
                          f"'{thread_label(threads[row - 1])}'; set Next, or '{NO_TARGET}' for none).")
        for field in TARGET_FIELDS:
            for target in split_targets(getattr(step, field)):
                if target not in ids:
                    issues.append(f"'{label}': {field} target '{target}' does not exist.")
        align = step.align.strip()
        if align:
            if align not in ids:
                issues.append(f"'{label}': align target '{align}' does not exist.")
            elif align == step.id:
                issues.append(f"'{label}': a step cannot align with itself.")
        if step.type == LOOP:
            effective = dict(outgoing_targets(steps, row - 1, threads))
            tries = loop_tries(step)
            if not effective["yes"] and step.yes.strip() != NO_TARGET:
                issues.append(f"'{label}': loop has no 'Yes' target (where to go once the condition is met).")
            if not effective["no"] and step.no.strip() != NO_TARGET:
                issues.append(f"'{label}': loop has nothing to repeat (set No to the first step to retry).")
            if step.tries.strip() and tries is None:
                issues.append(f"'{label}': tries must be a whole number of 1 or more (got '{step.tries}').")
            elif tries and not effective["out"] and step.out.strip() != NO_TARGET:
                issues.append(f"'{label}': loop has no 'Out of tries' target (where to go when the "
                              f"{tries} tries are used up).")
            elif not step.tries.strip() and split_targets(step.out):
                issues.append(f"'{label}': the 'Out of tries' target is only used when Tries is set "
                              "(no limit now).")
            if split_targets(step.next):
                issues.append(f"'{label}': loops don't use Next (Yes = go on, No = retry, "
                              "Out of tries = exception); Next is ignored.")
        else:
            if step.tries.strip():
                issues.append(f"'{label}': tries are only used by loop steps.")
            if split_targets(step.out):
                issues.append(f"'{label}': out-of-tries targets are only used by loop steps.")
        if step.type == END and any(split_targets(getattr(step, f)) for f in TARGET_FIELDS):
            issues.append(f"'{label}': end steps have no outgoing connections (targets ignored).")
        if step.type in (START, SEQUENTIAL) and (split_targets(step.yes) or split_targets(step.no)):
            issues.append(f"'{label}': yes/no targets are only used by condition and loop steps.")
        if step.type == CONDITION:
            if split_targets(step.next):
                issues.append(f"'{label}': condition steps use yes/no, not next.")
            if not split_targets(step.no) and step.no.strip() != NO_TARGET:
                issues.append(f"'{label}': condition has no 'No' target.")

    if steps:
        if not any(s.type == START for s in steps):
            issues.append("Workflow has no start step.")
        if not any(s.type == END for s in steps):
            issues.append("Workflow has no end step.")

    edges = build_edges(steps)
    from .layout import align_conflicts  # local import: layout depends on this module

    for a, b in align_conflicts(steps, edges):
        issues.append(f"'{a}': can't align with '{b}' because one comes after the other in the flow "
                      "(alignment ignored).")

    # Reachability from start steps.
    starts = [s.id for s in steps if s.type == START and s.id]
    if starts:
        adjacency: dict[str, list[str]] = {}
        for e in edges:
            adjacency.setdefault(e.src, []).append(e.dst)
        reached = set(starts)
        stack = list(starts)
        while stack:
            for nxt in adjacency.get(stack.pop(), []):
                if nxt not in reached:
                    reached.add(nxt)
                    stack.append(nxt)
        for step in steps:
            if step.id and step.id not in reached:
                issues.append(f"'{step.id}' is not reachable from a start step.")
    return issues


def unique_id(steps: list[Step], prefix: str = "S") -> str:
    """Next free ID in the thread ``prefix`` (highest number used + 1)."""
    existing = {s.id.lower() for s in steps}
    numbers = [int(m.group(2)) for s in steps if (m := _THREAD_RE.match(s.id.strip()))
               and m.group(1).lower() == prefix.lower()]
    n = max(numbers, default=0) + 1
    while f"{prefix}{n}".lower() in existing:
        n += 1
    return f"{prefix}{n}"


def new_thread_prefix(steps: list[Step]) -> str:
    """A single letter not yet used as a thread prefix (c, d, e, ... first)."""
    used = set(step_threads(steps))
    for letter in "cdefghijklmnopqrtuvwxyzab":
        if letter not in used:
            return letter
    n = 2
    while f"t{n}_" in used:
        n += 1
    return f"t{n}_"


def rename_step(steps: list[Step], old: str, new: str) -> None:
    """Change a step ID and update every reference to it."""
    for step in steps:
        if step.id == old:
            step.id = new
        for field in TARGET_FIELDS:
            targets = split_targets(getattr(step, field))
            if old in targets:
                setattr(step, field, ", ".join(new if t == old else t for t in targets))
        if step.align.strip() == old:
            step.align = new


def _index_of(steps: list[Step], step_id: str) -> int | None:
    return next((i for i, s in enumerate(steps) if s.id == step_id), None)


def _effective(steps: list[Step], index: int, kind: str) -> list[str]:
    return dict(outgoing_targets(steps, index)).get(kind, [])


def add_connection(steps: list[Step], src: str, dst: str, kind: str | None = None) -> str | None:
    """Connect ``src`` to ``dst``; returns the field used, or None if not possible.

    The new target is added to the *effective* targets, so an implicit
    following-row link is kept. Conditions use ``kind`` ("yes"/"no"; default:
    first branch that is empty); loops use "yes" (go on), "no" (retry) and "out" (exception).
    """
    index = _index_of(steps, src)
    if index is None or _index_of(steps, dst) is None or src == dst:
        return None
    step = steps[index]
    if step.type == END:
        return None
    if step.type == CONDITION:
        if kind not in ("yes", "no"):
            kind = "yes" if not _effective(steps, index, "yes") else "no"
    elif step.type == LOOP:
        if kind not in ("yes", "no", "out"):
            kind = next((k for k in ("yes", "no", "out") if not _effective(steps, index, k)), "out")
    else:
        kind = "next"
    targets = _effective(steps, index, kind)
    if dst not in targets:
        targets.append(dst)
    setattr(step, kind, ", ".join(targets))
    return kind


def remove_connection(steps: list[Step], src: str, dst: str, kind: str) -> bool:
    """Remove one connection; writes ``-`` if blank would re-create a default link."""
    index = _index_of(steps, src)
    if index is None or kind not in TARGET_FIELDS:
        return False
    targets = _effective(steps, index, kind)
    if dst not in targets:
        return False
    targets.remove(dst)
    if targets:
        value = ", ".join(targets)
    else:
        setattr(steps[index], kind, "")
        value = NO_TARGET if _effective(steps, index, kind) else ""
    setattr(steps[index], kind, value)
    return True


def freeze_implicit(steps: list[Step], index: int) -> None:
    """Write the row's implicit following-row link out explicitly (or ``-``).

    Call before inserting/appending a row after ``index`` so that step does not
    silently start pointing at the new row.
    """
    if not 0 <= index < len(steps):
        return
    step = steps[index]
    field = {START: "next", SEQUENTIAL: "next", CONDITION: "yes", LOOP: "yes"}.get(step.type)
    if field and not getattr(step, field).strip():
        targets = _effective(steps, index, field)
        setattr(step, field, ", ".join(targets) if targets else NO_TARGET)


def sample_steps() -> list[Step]:
    return [
        Step("S1", START, "Receive order"),
        Step("S2", SEQUENTIAL, "Check stock"),
        Step("S3", CONDITION, "In stock?", no="S6"),
        Step("S4", SEQUENTIAL, "Ship order"),
        Step("S5", END, "Done"),
        Step("S6", SEQUENTIAL, "Reorder items", next="S2"),
    ]
