"""Shared palette gesture routing regressions."""
import unittest
from app.engine.designer_palette_drag_router import PaletteDragRouter


class PaletteDragRouterTests(unittest.TestCase):
    def setUp(self):
        self.plans = []
        self.commits = []
        self.valid = {"root", "column"}

        def plan(key, target, generation):
            request = (key, target, generation)
            self.plans.append(request)
            return request if target in self.valid else None

        self.router = PaletteDragRouter(plan, self.commits.append)
        self.token = self.router.press("control.button", 10, 10, 7)

    def motion(self, x=20, target="root", generation=7):
        return self.router.motion(self.token, x, 10, generation, target)

    def release(self, x=20, target="root", generation=7, on_source=False):
        return self.router.release(self.token, x, 10, generation, target,
                                   on_source=on_source)

    def test_click_below_threshold_does_not_plan_or_commit(self):
        self.assertEqual("pending", self.motion(14).disposition)
        self.assertEqual("click", self.release(14, None, on_source=True).disposition)
        self.assertEqual([], self.plans)
        self.assertEqual([], self.commits)

    def test_below_threshold_release_outside_source_cancels(self):
        self.assertEqual("cancelled", self.release(14).disposition)

    def test_threshold_is_inclusive_and_drag_is_sticky(self):
        self.assertEqual("drag", self.motion(15).disposition)
        self.assertEqual("drag", self.motion(10, None).disposition)
        self.assertEqual("cancelled", self.release(10, None, on_source=True).disposition)
        self.assertEqual([], self.commits)

    def test_hover_validity_and_leave_clear_feedback(self):
        self.assertEqual("root", self.motion().target_id)
        self.assertIsNone(self.motion(target="leaf").target_id)
        self.assertIsNone(self.motion(target=None).target_id)
        self.assertEqual([], self.commits)

    def test_release_replans_final_target_and_commits_once(self):
        self.motion()
        result = self.release(target="column")
        self.assertEqual(("dropped", "column"), (result.disposition, result.target_id))
        self.assertEqual([("control.button", "root", 7),
                          ("control.button", "column", 7)], self.plans)
        self.assertEqual([self.plans[-1]], self.commits)
        self.assertEqual("ignored", self.release().disposition)
        self.assertEqual(1, len(self.commits))

    def test_previously_valid_target_rejected_on_release(self):
        self.motion()
        self.valid.clear()
        self.assertEqual("cancelled", self.release().disposition)
        self.assertEqual([], self.commits)

    def test_generation_change_cancels_and_suppresses_late_release(self):
        self.motion()
        self.assertEqual("cancelled", self.motion(generation=8).disposition)
        self.assertEqual("ignored", self.release(generation=8).disposition)
        self.assertEqual([], self.commits)

    def test_generation_change_at_release_cancels(self):
        self.motion()
        self.assertEqual("cancelled", self.release(generation=8).disposition)
        self.assertEqual([], self.commits)

    def test_cancelled_gesture_cannot_affect_new_press(self):
        self.router.cancel(self.token)
        new = self.router.press("control.label", 0, 0, 8)
        self.assertNotEqual(self.token, new)
        self.assertEqual("ignored", self.release().disposition)
        self.assertEqual("click", self.router.release(new, 0, 0, 8, None,
                                                       on_source=True).disposition)
        self.assertEqual([], self.commits)

    def test_second_press_does_not_replace_active_source(self):
        self.assertIsNone(self.router.press("control.label", 0, 0, 7))
        self.release()
        self.assertEqual([("control.button", "root", 7)], self.commits)

    def test_commit_failure_is_not_retried_by_duplicate_release(self):
        calls = []

        def reject(plan):
            calls.append(plan)
            raise ValueError("checked commit rejected")

        router = PaletteDragRouter(lambda *args: args, reject)
        token = router.press("control.button", 0, 0, 7)
        with self.assertRaises(ValueError):
            router.release(token, 5, 0, 7, "root", on_source=False)
        self.assertEqual("ignored", router.release(token, 5, 0, 7, "root",
                                                   on_source=False).disposition)
        self.assertEqual(1, len(calls))

    def test_unexpected_hover_error_retires_gesture(self):
        def fail(*args):
            raise RuntimeError("planner unavailable")

        router = PaletteDragRouter(fail, self.commits.append)
        token = router.press("control.button", 0, 0, 7)
        with self.assertRaises(RuntimeError):
            router.motion(token, 5, 0, 7, "root")
        self.assertEqual("ignored", router.release(token, 5, 0, 7, "root",
                                                   on_source=False).disposition)
        self.assertEqual([], self.commits)


class PalettePreviewDragIntegrationTests(unittest.TestCase):
    def setUp(self):
        from app.engine.designer_palette_preview_drag import PalettePreviewDrag
        from app.framework.components import Button, ControlColumn
        from app.framework.designer import DesignerIdentityMap, capture_component_tree
        from app.framework.designer_component_palette import DesignerComponentPalette
        from app.framework.designer_component_placement import DesignerComponentPlacementSurface
        from app.framework.designer_workspace import DesignerWorkspace
        from tests.presentation.test_designer_component_palette import FakeComponentPaletteHost
        from tests.presentation.test_designer_component_placement import FakePlacementHost
        leaf = Button("Run")
        root = ControlColumn((leaf,))
        ids = DesignerIdentityMap(prefix="drag")
        ids.bind(root, "root")
        ids.bind(leaf, "leaf")
        self.workspace = DesignerWorkspace.create(capture_component_tree(root, identities=ids))
        self.addCleanup(self.workspace.close)
        self.requests, self.feedback, self.inserts, self.errors = [], [], [], []
        self.palette = DesignerComponentPalette(self.workspace, FakeComponentPaletteHost(), on_request=self.requests.append)
        self.placement = DesignerComponentPlacementSurface(self.workspace, FakePlacementHost())
        self.target = "root"
        self.drag = PalettePreviewDrag(self.palette, self.placement,
            hit_test=lambda x, y: self.target, highlight=self.feedback.append,
            on_insert=self.inserts.append, on_error=self.errors.append)

    def test_real_planning_and_release_are_one_checked_insert(self):
        self.drag.press("control.label", 0, 0)
        self.drag.motion(10, 0)
        self.assertEqual("root", self.feedback[-1])
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.drag.release(10, 0)
        self.drag.release(10, 0)
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertEqual([self.workspace.state.selected_id], self.inserts)
        self.assertEqual([], self.requests)
        self.assertEqual([], self.errors)
        self.assertIsNone(self.feedback[-1])

    def test_leaf_rejection_does_not_promote_to_parent_or_placement(self):
        self.drag.press("control.label", 0, 0)
        self.drag.motion(10, 0)
        self.target = "leaf"
        self.drag.motion(10, 0)
        self.assertIsNone(self.feedback[-1])
        self.drag.release(10, 0)
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertFalse(self.placement.state.active)
        self.assertEqual([], self.requests)

    def test_active_placement_and_preview_draft_reject_drop(self):
        self.placement.begin(self.palette.request_for("control.button"))
        self.drag.press("control.label", 0, 0)
        self.drag.motion(10, 0)
        self.assertIsNone(self.feedback[-1])
        self.drag.release(10, 0)
        self.assertTrue(self.placement.state.active)
        self.placement.cancel()
        self.drag.press("control.label", 0, 0)
        self.drag.motion(10, 0)
        self.workspace.preview_host.preview_property("leaf", "label", "Draft")
        self.drag.release(10, 0)
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertEqual([], self.inserts)
        self.assertEqual([], self.errors)
        self.assertIsNone(self.feedback[-1])


if __name__ == "__main__":
    unittest.main()
