"""Undo/redo history of JSON-able snapshots."""
from __future__ import annotations

import copy

LIMIT = 100


class History:
    def __init__(self, limit: int = LIMIT) -> None:
        self.limit = limit
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._last_key: str | None = None

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._last_key = None

    def push(self, state: dict, merge_key: str | None = None) -> None:
        """Record ``state`` (the state *before* a change).

        Consecutive pushes with the same non-None ``merge_key`` count as one
        change, so e.g. a run of nudges is undone in one step.
        """
        if merge_key is not None and merge_key == self._last_key and self._undo:
            return
        self._undo.append(copy.deepcopy(state))
        del self._undo[: -self.limit]
        self._redo.clear()
        self._last_key = merge_key

    def break_merge(self) -> None:
        self._last_key = None

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self, current: dict) -> dict | None:
        if not self._undo:
            return None
        self._redo.append(copy.deepcopy(current))
        self._last_key = None
        return self._undo.pop()

    def redo(self, current: dict) -> dict | None:
        if not self._redo:
            return None
        self._undo.append(copy.deepcopy(current))
        self._last_key = None
        return self._redo.pop()
