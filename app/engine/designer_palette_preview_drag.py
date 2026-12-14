"""Presentation-only palette gesture adapter over the checked placement surface."""
from app.engine.designer_palette_drag_router import PaletteDragRouter


class PalettePreviewDrag:
    """Bind the shared router to the current preview; hosts supply native hit testing.

    A dedicated drag affordance leaves the ordinary click/keyboard activation
    independent. No invalid target is promoted to an ancestor or to Placement.
    """

    def __init__(self, palette, placement, *, hit_test, highlight, on_insert, on_error,
                 diagnostics=None):
        self.palette = palette
        self.placement = placement
        self.hit_test = hit_test
        self.highlight = highlight
        self.on_insert = on_insert
        self.on_error = on_error
        if diagnostics is not None and not callable(diagnostics):
            raise TypeError("palette preview diagnostics must be callable")
        self._diagnostics = diagnostics
        self.token = None
        self.router = PaletteDragRouter(self._plan, self._commit)

    def _trace(self, event, **fields):
        if self._diagnostics is not None:
            self._diagnostics("palette_drag." + event, **fields)

    def _generation(self):
        return self.palette.workspace.preview_host.generation

    def _plan(self, key, target, generation):
        try:
            plan = self.placement.plan_preview_drop(
                self.palette.request_for(key), target, generation
            )
            self._trace("plan", key=key, target=target,
                        generation=generation, accepted=plan is not None)
            return plan
        except (ValueError, KeyError) as exc:
            self._trace("plan_rejected", key=key, target=target,
                        error=str(exc))
            return None

    def _commit(self, plan):
        node_id = self.placement.commit_preview_drop(plan)
        self._trace("committed", node=node_id)
        self.on_insert(node_id)

    def press(self, key, x, y):
        if self.token is not None or self.palette.workspace.closed:
            return False
        self.token = self.router.press(key, x, y, self._generation())
        self._trace("press", key=key, x=x, y=y, token=self.token)
        return self.token is not None

    def cancel(self):
        token, self.token = self.token, None
        if token is not None:
            self.router.cancel(token)
            self._trace("cancel", token=token)
        self.highlight(None)

    def motion(self, x, y):
        if self.token is None:
            return
        try:
            target = self.hit_test(x, y)
            feedback = self.router.motion(self.token, x, y, self._generation(), target)
            self._trace("motion", x=x, y=y, target=target,
                        disposition=feedback.disposition,
                        accepted_target=feedback.target_id)
            if feedback.disposition in ("cancelled", "ignored"):
                self.cancel()
            else:
                self.highlight(feedback.target_id)
            return feedback
        except Exception as exc:
            self._trace("motion_error", error=repr(exc))
            self.cancel()
            self.on_error(exc)

    def release(self, x, y):
        token, self.token = self.token, None
        if token is None:
            return
        try:
            self.highlight(None)
            # Re-hit-test after clearing any disposable target outline.
            target = self.hit_test(x, y)
            feedback = self.router.release(
                token, x, y, self._generation(), target, on_source=False
            )
            self._trace("release", x=x, y=y, target=target,
                        disposition=feedback.disposition,
                        accepted_target=feedback.target_id)
        except Exception as exc:
            self._trace("release_error", error=repr(exc))
            self.router.cancel(token)
            self.on_error(exc)
