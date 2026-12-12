"""Presentation-only palette gesture adapter over the checked placement surface."""
from app.engine.designer_palette_drag_router import PaletteDragRouter


class PalettePreviewDrag:
    """Bind the shared router to the current preview; hosts supply native hit testing.

    A dedicated drag affordance leaves the ordinary click/keyboard activation
    independent. No invalid target is promoted to an ancestor or to Placement.
    """

    def __init__(self, palette, placement, *, hit_test, highlight, on_insert, on_error):
        self.palette = palette
        self.placement = placement
        self.hit_test = hit_test
        self.highlight = highlight
        self.on_insert = on_insert
        self.on_error = on_error
        self.token = None
        self.router = PaletteDragRouter(self._plan, self._commit)

    def _generation(self):
        return self.palette.workspace.preview_host.generation

    def _plan(self, key, target, generation):
        try:
            return self.placement.plan_preview_drop(self.palette.request_for(key), target, generation)
        except (ValueError, KeyError):
            return None

    def _commit(self, plan):
        node_id = self.placement.commit_preview_drop(plan)
        self.on_insert(node_id)

    def press(self, key, x, y):
        if self.token is not None or self.palette.workspace.closed:
            return False
        self.token = self.router.press(key, x, y, self._generation())
        return self.token is not None

    def cancel(self):
        token, self.token = self.token, None
        if token is not None:
            self.router.cancel(token)
        self.highlight(None)

    def motion(self, x, y):
        if self.token is None:
            return
        try:
            feedback = self.router.motion(self.token, x, y, self._generation(), self.hit_test(x, y))
            if feedback.disposition in ("cancelled", "ignored"):
                self.cancel()
            else:
                self.highlight(feedback.target_id)
        except Exception as exc:
            self.cancel()
            self.on_error(exc)

    def release(self, x, y):
        token, self.token = self.token, None
        if token is None:
            return
        try:
            self.highlight(None)
            # Re-hit-test after clearing any disposable target outline.
            self.router.release(token, x, y, self._generation(), self.hit_test(x, y), on_source=False)
        except Exception as exc:
            self.router.cancel(token)
            self.on_error(exc)
