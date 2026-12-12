"""Reconstructed T14A: palette drop planning without native gesture policy."""
from dataclasses import replace
import unittest

from app.framework.components import Button, ControlColumn, ControlGrid, Label
from app.framework.designer import DesignerIdentityMap, capture_component_tree
from app.framework.designer_component_palette import DesignerComponentPalette
from app.framework.designer_component_placement import DesignerComponentPlacementSurface
from app.framework.designer_structure import locate_designer_node
from app.framework.designer_workspace import DesignerWorkspace
from tests.presentation.test_designer_component_palette import FakeComponentPaletteHost
from tests.presentation.test_designer_component_placement import FakePlacementHost


class DesignerPalettePreviewDropTests(unittest.TestCase):
    def setUp(self):
        button = Button("Run")
        target = ControlColumn((button,))
        grid = ControlGrid(())
        root = ControlColumn((target, grid))
        ids = DesignerIdentityMap(prefix="drop")
        for component, key in ((root, "root"), (target, "target"), (button, "run"), (grid, "grid")):
            ids.bind(component, key)
        self.snapshot = capture_component_tree(root, identities=ids)
        self.workspace = DesignerWorkspace.create(self.snapshot)
        self.addCleanup(self.workspace.close)
        self.requests, self.changes = [], []
        self.palette = DesignerComponentPalette(self.workspace, FakeComponentPaletteHost(), on_request=self.requests.append)
        self.placement = DesignerComponentPlacementSurface(self.workspace, FakePlacementHost(), on_change=self.changes.append)

    def plan(self, key="control.label", target="target", generation=None):
        if generation is None:
            generation = self.workspace.preview_host.generation
        return self.placement.plan_preview_drop(self.palette.request_for(key), target, generation)

    def test_request_for_is_non_dispatching_and_click_still_dispatches(self):
        self.workspace.select_and_focus_node("run")
        request = self.palette.request_for("control.label")
        self.assertEqual("run", request.target_hint)
        self.assertEqual([], self.requests)
        self.assertEqual(request, self.palette.activate("control.label"))
        self.assertEqual([request], self.requests)
        self.assertEqual(0, self.workspace.session.undo_depth)

    def test_plan_ignores_selection_hint_and_is_neutral(self):
        self.workspace.select_and_focus_node("grid")
        state = self.workspace.state
        plan = self.plan()
        self.assertEqual(("target", "children", 1), (plan.target_id, plan.slot_key, plan.index))
        self.assertIs(self.snapshot, self.workspace.session.snapshot)
        self.assertEqual(state, self.workspace.state)
        self.assertEqual([], self.requests)
        self.assertEqual([], self.changes)
        self.assertFalse(self.placement.state.active)

    def test_exact_target_leaf_missing_and_complex_grid_rejected_without_fallback(self):
        for target in ("run", "missing", "grid", ""):
            with self.subTest(target=target):
                with self.assertRaises((ValueError, KeyError)):
                    self.plan(target=target)
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertIs(self.snapshot, self.workspace.session.snapshot)

    def test_sparse_creation_and_catalog_entry_validation(self):
        with self.assertRaisesRegex(ValueError, "cannot be created as a sparse node"):
            self.plan(key="structure.split")
        request = replace(self.palette.request_for("control.label"), label="fabricated")
        with self.assertRaisesRegex(ValueError, "does not match catalog"):
            self.placement.plan_preview_drop(request, "target", self.workspace.preview_host.generation)
        self.assertEqual([], self.changes)

    def test_commit_adds_missing_type_and_one_history_entry_preserves_identity(self):
        self.assertNotIn("control.label", {d["key"] for d in self.snapshot.types})
        plan = self.plan()
        inserted = self.placement.commit_preview_drop(plan)
        self.assertEqual(plan.node_id, inserted)
        self.assertEqual("target", locate_designer_node(self.workspace.session.snapshot, inserted).parent_id)
        self.assertEqual("Label", self.workspace.preview_host.component(inserted).text)
        self.assertEqual(inserted, self.workspace.state.selected_id)
        self.assertEqual(inserted, self.workspace.state.focused_id)
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertEqual(1, len(self.changes))
        self.assertFalse(self.placement.state.active)
        self.assertTrue(self.workspace.undo())
        self.assertEqual(self.snapshot, self.workspace.session.snapshot)
        self.assertTrue(self.workspace.redo())
        self.assertEqual("Label", self.workspace.preview_host.component(inserted).text)

    def test_repeated_commit_and_stale_generation_rejected(self):
        plan = self.plan()
        self.placement.commit_preview_drop(plan)
        with self.assertRaisesRegex(ValueError, "stale or draft"):
            self.placement.commit_preview_drop(plan)
        self.assertEqual(1, self.workspace.session.undo_depth)
        with self.assertRaisesRegex(ValueError, "stale or draft"):
            self.plan(generation=plan.preview_generation)

    def test_live_draft_refuses_plan_and_commit(self):
        plan = self.plan()
        self.assertTrue(self.workspace.preview_host.preview_property("run", "label", "Draft"))
        self.assertTrue(self.workspace.preview_host.has_preview_draft)
        with self.assertRaisesRegex(ValueError, "stale or draft"):
            self.plan()
        with self.assertRaisesRegex(ValueError, "stale or draft"):
            self.placement.commit_preview_drop(plan)
        self.assertIs(self.snapshot, self.workspace.session.snapshot)
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertTrue(self.workspace.preview_host.cancel_preview_draft())
        self.assertTrue(self.plan())

    def test_active_explicit_placement_does_not_get_replaced(self):
        plan = self.plan()
        state = self.placement.begin(self.palette.request_for("control.button"))
        with self.assertRaisesRegex(ValueError, "explicit Placement"):
            self.plan()
        with self.assertRaisesRegex(ValueError, "explicit Placement"):
            self.placement.commit_preview_drop(plan)
        self.assertEqual(state, self.placement.state)
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertTrue(self.placement.commit())

    def test_tampered_plan_or_different_surface_rejected(self):
        plan = self.plan()
        for altered in (replace(plan, index=0), replace(plan, node_id="tampered"), replace(plan, slot_key="wrong")):
            with self.assertRaisesRegex(ValueError, "no longer matches"):
                self.placement.commit_preview_drop(altered)
        other = DesignerComponentPlacementSurface(self.workspace, FakePlacementHost())
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            other.commit_preview_drop(plan)
        self.assertIs(self.snapshot, self.workspace.session.snapshot)
        self.assertEqual([], self.changes)

    def test_collision_safe_id_allocation_and_closed_workspace(self):
        first = self.placement.commit_preview_drop(self.plan())
        second_plan = self.plan()
        self.assertNotEqual(first, second_plan.node_id)
        self.placement.commit_preview_drop(second_plan)
        self.assertEqual(2, self.workspace.session.undo_depth)
        request = self.palette.request_for("control.label")
        generation = self.workspace.preview_host.generation
        self.workspace.close()
        with self.assertRaisesRegex(RuntimeError, "closed"):
            self.placement.plan_preview_drop(request, "target", generation)
