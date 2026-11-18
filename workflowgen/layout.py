"""Automatic top-to-bottom layout of workflow steps."""
from __future__ import annotations

from .model import CONDITION, LOOP, START, Edge, Step, main_thread, step_threads

H_GAP = 50  # horizontal space between neighbouring shapes
V_GAP = 55  # vertical space between ranks
THREAD_GAP = 90  # space between thread columns (leaves room for loop-back arrows)


def find_back_edges(steps: list[Step], edges: list[Edge]) -> set[str]:
    """Edges that close a loop (found by DFS from start steps first)."""
    ids = [s.id for s in steps]
    out: dict[str, list[Edge]] = {i: [] for i in ids}
    has_incoming: set[str] = set()
    for e in edges:
        out.setdefault(e.src, []).append(e)
        has_incoming.add(e.dst)

    types = {s.id: s.type for s in steps}
    roots = [i for i in ids if types[i] == START]
    roots += [i for i in ids if i not in has_incoming and i not in roots]
    roots += [i for i in ids if i not in roots]

    state: dict[str, int] = {}  # 1 = on stack, 2 = done
    back: set[str] = set()

    for root in roots:
        if state.get(root):
            continue
        # Iterative DFS so long workflows don't hit the recursion limit.
        state[root] = 1
        stack = [(root, iter(out.get(root, [])))]
        while stack:
            node, children = stack[-1]
            edge = next(children, None)
            if edge is None:
                state[node] = 2
                stack.pop()
            elif state.get(edge.dst) == 1:
                back.add(edge.key)
            elif not state.get(edge.dst):
                state[edge.dst] = 1
                stack.append((edge.dst, iter(out.get(edge.dst, []))))
    return back


def _ranks(ids: list[str], order: dict[str, int], dag: list[Edge], minimum: dict[str, int]) -> dict[str, int]:
    """Longest-path ranking via Kahn's algorithm, each node at least ``minimum[node]``."""
    indegree = {i: 0 for i in ids}
    for e in dag:
        indegree[e.dst] += 1
    rank = dict(minimum)
    ready = sorted((i for i in ids if indegree[i] == 0), key=order.get)
    while ready:
        node = ready.pop(0)
        for e in dag:
            if e.src == node:
                rank[e.dst] = max(rank[e.dst], rank[node] + 1)
                indegree[e.dst] -= 1
                if indegree[e.dst] == 0:
                    ready.append(e.dst)
                    ready.sort(key=order.get)
    return rank


def align_pairs(steps: list[Step]) -> list[tuple[str, str]]:
    """(step, step to align with) for every valid Align cell."""
    ids = {s.id for s in steps if s.id}
    return [(s.id, s.align.strip()) for s in steps
            if s.id and s.align.strip() in ids and s.align.strip() != s.id]


def _conflicting_pairs(ids, dag: list[Edge], pairs) -> list[tuple[str, str]]:
    """Pairs that can never share a row because one step comes after the other."""
    children: dict[str, list[str]] = {i: [] for i in ids}
    for e in dag:
        children[e.src].append(e.dst)

    def reaches(src: str, dst: str) -> bool:
        seen, stack = {src}, [src]
        while stack:
            for nxt in children.get(stack.pop(), []):
                if nxt == dst:
                    return True
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return False

    return [(a, b) for a, b in pairs if reaches(a, b) or reaches(b, a)]


def align_conflicts(steps: list[Step], edges: list[Edge]) -> list[tuple[str, str]]:
    """Align pairs that cannot be honoured (for the Checks list)."""
    ids = list(dict.fromkeys(s.id for s in steps if s.id))
    back = find_back_edges(steps, edges)
    dag = [e for e in edges if e.key not in back and e.src in ids and e.dst in ids]
    return _conflicting_pairs(ids, dag, align_pairs(steps))


def auto_layout(
    steps: list[Step], edges: list[Edge], sizes: dict[str, tuple[float, float]],
    step_gap: float = V_GAP, branch_gap: float = H_GAP, thread_gap: float = THREAD_GAP,
) -> dict[str, tuple[float, float]]:
    """Return centre positions ``{step id: (x, y)}``.

    ``step_gap`` is the space between ranks (along the flow), ``branch_gap``
    between shapes side by side, ``thread_gap`` between thread blocks.

    Ranks are longest paths over the loop-free part of the graph. Each node is
    placed under its parents; "No" branches of conditions go to the right.
    Each thread (ID prefix, see ``model.step_threads``) gets its own block of
    columns, main thread first, the others to the right in table order.
    """
    order: dict[str, int] = {}
    for i, s in enumerate(steps):
        order.setdefault(s.id, i)
    ids = list(order)
    if not ids:
        return {}
    types = {s.id: s.type for s in steps}

    back = find_back_edges(steps, edges)
    dag = [e for e in edges if e.key not in back and e.src in order and e.dst in order]

    # Rows: longest paths, raised so that aligned pairs share a row.
    wanted = align_pairs(steps)
    impossible = set(_conflicting_pairs(ids, dag, wanted))
    pairs = [p for p in wanted if p not in impossible]
    rank = _ranks(ids, order, dag, {i: 0 for i in ids})
    for _ in range(2 * len(ids) + 2):
        minimum = dict(rank)
        changed = False
        for a, b in pairs:
            row = max(rank[a], rank[b])
            for node in (a, b):
                if rank[node] < row:
                    minimum[node] = row
                    changed = True
        if not changed:
            break
        rank = _ranks(ids, order, dag, minimum)
    else:  # constraints fight each other through a chain of pairs: ignore them
        rank = _ranks(ids, order, dag, {i: 0 for i in ids})

    by_rank: dict[int, list[str]] = {}
    for i in ids:
        by_rank.setdefault(rank[i], []).append(i)

    # Vertical positions: stack ranks using the tallest shape in each.
    y_of_rank: dict[int, float] = {}
    y = 0.0
    prev_half = 0.0
    for r in sorted(by_rank):
        half = max(sizes[i][1] for i in by_rank[r]) / 2
        y = 0.0 if r == min(by_rank) else y + prev_half + step_gap + half
        y_of_rank[r] = y
        prev_half = half

    # Threads (ID prefixes) each get their own block of columns, main thread first.
    row_threads = step_threads(steps)
    thread: dict[str, str] = {}
    for s, t in zip(steps, row_threads):
        thread.setdefault(s.id, t)
    first = main_thread(steps, row_threads)
    thread_order = [first] + [t for t in dict.fromkeys(row_threads) if t != first]

    # Only parents in the same thread pull a node sideways; a thread's entry
    # step starts at its own column base.
    parents: dict[str, list[Edge]] = {i: [] for i in ids}
    for e in dag:
        if thread[e.src] == thread[e.dst]:
            parents[e.dst].append(e)

    x: dict[str, float] = {}
    for t in thread_order:
        for r in sorted(by_rank):
            members = [n for n in by_rank[r] if thread[n] == t]
            desired: dict[str, float] = {}
            for node in members:
                values = []
                for e in parents[node]:
                    px = x[e.src]
                    if (e.kind, types.get(e.src)) in (("no", CONDITION), ("out", LOOP)):
                        px += sizes[e.src][0] / 2 + branch_gap + sizes[node][0] / 2
                    values.append(px)
                desired[node] = sum(values) / len(values) if values else 0.0
            prev = None
            for node in sorted(members, key=lambda n: (desired[n], order[n])):
                want = desired[node]
                if prev is not None:
                    want = max(want, x[prev] + sizes[prev][0] / 2 + branch_gap + sizes[node][0] / 2)
                x[node] = want
                prev = node

    # Shift each thread's block to the right of the previous one.
    right_edge = None
    for t in thread_order:
        members = [n for n in ids if thread[n] == t]
        if not members:
            continue
        left = min(x[n] - sizes[n][0] / 2 for n in members)
        right = max(x[n] + sizes[n][0] / 2 for n in members)
        shift = 0.0 if right_edge is None else right_edge + thread_gap - left
        for n in members:
            x[n] += shift
        right_edge = right + shift

    return {i: (x[i], y_of_rank[rank[i]]) for i in ids}
