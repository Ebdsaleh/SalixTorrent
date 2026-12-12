"""Provisional host-side palette gesture routing; no document ownership.

Adapters supply current preview generation and exact stable target IDs. The
planner wrapper returns None for expected placement rejection, and the checked
commit wrapper remains the sole semantic mutation path. Native click handlers
must honour the returned disposition; this class does not bind toolkit events.
"""
from dataclasses import dataclass
from typing import Callable, Generic, Literal, TypeVar

Plan = TypeVar("Plan")
Disposition = Literal["ignored", "pending", "click", "drag", "cancelled", "dropped"]


@dataclass(frozen=True)
class Feedback:
    disposition: Disposition
    target_id: str | None = None


@dataclass
class _Press:
    token: int
    key: str
    x: int
    y: int
    generation: int
    dragging: bool = False


class PaletteDragRouter(Generic[Plan]):
    """One press at a time; a thresholded drag can never become a click."""

    def __init__(self, plan: Callable[[str, str, int], Plan | None],
                 commit: Callable[[Plan], None], *, threshold: int = 5):
        if threshold < 1:
            raise ValueError("threshold must be positive")
        self._plan = plan
        self._commit = commit
        self._threshold_sq = threshold ** 2
        self._press: _Press | None = None
        self._next_token = 0

    def press(self, key: str, x: int, y: int, generation: int) -> int | None:
        if self._press is not None or not key:
            return None
        self._next_token += 1
        self._press = _Press(self._next_token, key, x, y, generation)
        return self._next_token

    def cancel(self, token: int) -> Feedback:
        if self._press is None or self._press.token != token:
            return Feedback("ignored")
        self._press = None
        return Feedback("cancelled")

    def _sample(self, token: int, x: int, y: int, generation: int):
        press = self._press
        if press is None or press.token != token:
            return None, Feedback("ignored")
        if generation != press.generation:
            return None, self.cancel(token)
        if (x - press.x) ** 2 + (y - press.y) ** 2 >= self._threshold_sq:
            press.dragging = True
        return press, Feedback("drag" if press.dragging else "pending")

    def motion(self, token: int, x: int, y: int, generation: int,
               target_id: str | None) -> Feedback:
        press, feedback = self._sample(token, x, y, generation)
        if press is None or not press.dragging or not target_id:
            return feedback
        try:
            plan = self._plan(press.key, target_id, generation)
        except Exception:
            self.cancel(token)
            raise
        if self._press is not press:
            return Feedback("ignored")
        return Feedback("drag", target_id if plan is not None else None)

    def release(self, token: int, x: int, y: int, generation: int,
                target_id: str | None, *, on_source: bool) -> Feedback:
        press, feedback = self._sample(token, x, y, generation)
        if press is None:
            return feedback
        # Retire the gesture before callbacks: duplicate releases cannot commit.
        self._press = None
        if not press.dragging:
            return Feedback("click" if on_source else "cancelled")
        if not target_id:
            return Feedback("cancelled")
        # Never commit a cached hover plan. The checked semantic owner validates
        # the final target again, including generation, drafts and placement.
        plan = self._plan(press.key, target_id, generation)
        if plan is None:
            return Feedback("cancelled")
        self._commit(plan)
        return Feedback("dropped", target_id)
