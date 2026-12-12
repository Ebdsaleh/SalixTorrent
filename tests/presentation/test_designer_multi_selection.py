"""Semantic multi-selection: stable IDs, primary compatibility and history neutrality."""
from __future__ import annotations

import unittest

from app.framework.components import Button, ControlColumn
from app.framework.designer import DesignerIdentityMap, capture_component_tree
from app.framework.designer_editing import DesignerEditSession
from app.framework.designer_selection import DesignerSelectionModel, DesignerSelectionState
from app.framework.designer_workspace import DesignerWorkspace
from app.framework.designer_hierarchy_panel import DesignerHierarchyPanel
from app.framework.designer_preview_selection import DesignerPreviewSelectionSurface
from app.framework.designer_inspector_panel import DesignerInspectorPanel
from app.framework.designer_preview_resize import DesignerPreviewResizeSurface
from app.framework.designer_shell import (
    DesignerShellCommands, DESIGNER_COPY_COMMAND, DESIGNER_PASTE_COMMAND,
    DESIGNER_DUPLICATE_COMMAND, DESIGNER_REMOVE_COMMAND, DESIGNER_MOVE_UP_COMMAND,
    DESIGNER_MOVE_DOWN_COMMAND, DESIGNER_UNDO_COMMAND, DESIGNER_REVEAL_SELECTION_COMMAND,
)
from tests.presentation.test_designer_hierarchy_panel import FakeHierarchyPanelHost
from tests.presentation.test_designer_preview_selection import FakePreviewSelectionHost
from tests.presentation.test_designer_inspector_panel import FakeInspectorPanelHost
from tests.presentation.test_designer_preview_resize import RecordingResizeHost


def snapshot():
    a, b, c = Button("A"), Button("B"), Button("C")
    inner = ControlColumn((b, c))
    root = ControlColumn((a, inner))
    ids = DesignerIdentityMap(prefix="multi")
    for component, name in ((root, "root"), (inner, "inner"), (a, "a"), (b, "b"), (c, "c")):
        ids.bind(component, name)
    return capture_component_tree(root, identities=ids)


class DesignerMultiSelectionTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = snapshot()
        self.model = DesignerSelectionModel(self.snapshot)

    def select(self, node, mode="replace", **kwargs):
        return self.model.select(self.snapshot, node, mode=mode, **kwargs)

    def test_legacy_state_constructor_and_frozen_order(self):
        self.assertEqual(("a",), DesignerSelectionState("a", "b").selected_ids)
        self.select("a")
        saved = self.model.state
        self.select("b", "add")
        self.assertEqual(("a",), saved.selected_ids)
        self.assertEqual(("a", "b"), self.model.state.selected_ids)
        with self.assertRaises(ValueError):
            DesignerSelectionState("a", "", ("a", "a"))
        with self.assertRaises(ValueError):
            DesignerSelectionState("a", "", ("a", "b"))

    def test_add_promotes_without_duplicates_and_reports_noop(self):
        self.select("a")
        self.assertTrue(self.select("b", "add"))
        self.assertFalse(self.select("b", "add"))
        self.assertTrue(self.select("a", "add"))
        self.assertEqual(("b", "a"), self.model.selected_ids)
        self.assertEqual("a", self.model.selected_id)

    def test_toggle_primary_falls_back_to_last_selected(self):
        for node in ("a", "b", "c"):
            self.select(node, "toggle")
        self.select("b", "toggle")
        self.assertEqual(("a", "c"), self.model.selected_ids)
        self.select("c", "toggle")
        self.assertEqual("a", self.model.selected_id)
        self.select("a", "toggle")
        self.assertFalse(self.model.has_selection)
        self.assertEqual("", self.model.selected_id)

    def test_replace_even_same_primary_collapses_selection(self):
        self.select("a")
        self.select("b", "add")
        self.assertTrue(self.select("b"))
        self.assertEqual(("b",), self.model.selected_ids)
        self.assertFalse(self.select("b"))
        self.select("a", "add")
        self.model.select_and_focus(self.snapshot, "a")
        self.assertEqual(("a",), self.model.selected_ids)

    def test_focus_remains_independent_when_toggling_off(self):
        self.select("a", focus=True)
        self.select("b", "add", focus=True)
        self.select("b", "toggle", focus=True)
        self.assertEqual(("a",), self.model.selected_ids)
        self.assertEqual("b", self.model.focused_id)
        self.model.clear_selection()
        self.assertEqual("b", self.model.focused_id)
        self.assertFalse(self.model.has_selection)
        self.model.focus(self.snapshot, "c", select=True)
        self.assertEqual(("c",), self.model.selected_ids)

    def test_invalid_mode_or_id_is_atomic(self):
        self.select("a", focus=True)
        before = self.model.state
        with self.assertRaises(ValueError):
            self.select("b", "unknown", focus=True)
        with self.assertRaises(KeyError):
            self.select("missing", "toggle", focus=True)
        self.assertEqual(before, self.model.state)

    def test_partial_deletion_drops_members_without_adding_parent(self):
        session = DesignerEditSession(self.snapshot)
        session.select_node("a")
        session.select_node("b", mode="add")
        session.select_node("c", mode="add", focus=True)
        session.remove_node("inner")
        self.assertEqual(("a",), session.selected_node_ids)
        self.assertEqual("a", session.selected_node_id)
        self.assertEqual("root", session.focused_node_id)
        session.undo()
        self.assertEqual(("a",), session.selected_node_ids)
        session.redo()
        self.assertEqual(("a",), session.selected_node_ids)

    def test_all_removed_falls_back_once_to_old_primary_ancestor(self):
        session = DesignerEditSession(self.snapshot)
        session.select_node("b")
        session.select_node("c", mode="add")
        session.remove_node("inner")
        self.assertEqual(("root",), session.selected_node_ids)
        session.undo()
        self.assertEqual(("root",), session.selected_node_ids)

    def test_reordering_and_reparenting_preserve_interaction_order(self):
        session = DesignerEditSession(self.snapshot)
        session.select_node("c")
        session.select_node("b", mode="add")
        before = session.selection_state
        session.move_node("c", 0)
        session.reparent_node("b", "root")
        self.assertEqual(before, session.selection_state)
        session.undo()
        session.redo()
        self.assertEqual(before, session.selection_state)

    def test_selection_does_not_change_history_dirty_or_redo(self):
        session = DesignerEditSession(self.snapshot)
        session.set_property("a", "label", "Changed")
        session.undo()
        before = session.snapshot
        session.select_node("a")
        session.select_node("b", mode="add")
        session.select_node("a", mode="toggle")
        self.assertIs(before, session.snapshot)
        self.assertFalse(session.is_dirty)
        self.assertEqual(0, session.undo_depth)
        self.assertEqual(1, session.redo_depth)

    def test_workspace_projection_and_preview_rebuild_keep_ids(self):
        workspace = DesignerWorkspace.create(self.snapshot)
        self.addCleanup(workspace.close)
        host = workspace.preview_host
        generation = host.generation
        workspace.select_node("a")
        workspace.select_node("b", mode="add", focus=True)
        state = workspace.state
        self.assertEqual(("a", "b"), state.selected_ids)
        self.assertEqual(["a", "b"], state.to_descriptor()["selection"]["selected_ids"])
        self.assertEqual("b", state.inspector.node_id)
        self.assertEqual(generation, host.generation)
        old = host.selected_component
        workspace.set_selected_property("label", "Edited B")
        self.assertEqual(("a", "b"), workspace.state.selected_ids)
        self.assertIsNot(old, host.selected_component)
        self.assertEqual("A", host.component("a").label)
        self.assertEqual("Edited B", host.selected_component.label)
        workspace.undo()
        workspace.redo()
        self.assertEqual(("a", "b"), workspace.state.selected_ids)

    def test_closed_workspace_refuses_multi_selection(self):
        workspace = DesignerWorkspace.create(self.snapshot)
        workspace.close()
        with self.assertRaises(RuntimeError):
            workspace.select_node("a", mode="toggle")


class DesignerMultiSelectionPresentationTests(unittest.TestCase):
    def setUp(self):
        self.workspace = DesignerWorkspace.create(snapshot())
        self.addCleanup(self.workspace.close)
        self.workspace.select_node("a", focus=True)

    def add_b(self):
        self.workspace.select_node("b", mode="add", focus=True)

    def test_hierarchy_membership_and_primary_remain_distinct(self):
        self.add_b()
        self.workspace.expand_hierarchy_node("inner")
        rows = self.workspace.state.hierarchy_rows
        self.assertEqual(("a", "b"), tuple(r.node_id for r in rows if r.selection_member))
        self.assertEqual(("b",), tuple(r.node_id for r in rows if r.selected))
        self.workspace.collapse_hierarchy_node("inner")
        self.assertEqual(("a", "b"), self.workspace.state.selected_ids)
        self.assertEqual(("a",), tuple(r.node_id for r in self.workspace.state.hierarchy_rows
                                      if r.selection_member))

    def test_preview_membership_and_primary_remain_distinct(self):
        self.add_b()
        surface = DesignerPreviewSelectionSurface(self.workspace, FakePreviewSelectionHost())
        self.assertEqual(("a", "b"), tuple(t.node_id for t in surface.targets if t.selection_member))
        self.assertEqual(("b",), tuple(t.node_id for t in surface.targets if t.selected))
        self.assertEqual(("b",), tuple(t.node_id for t in surface.targets if t.focused))

    def test_hierarchy_callback_modes_preserve_legacy_replace(self):
        self.workspace.expand_hierarchy_node("inner")
        host = FakeHierarchyPanelHost()
        panel = DesignerHierarchyPanel(self.workspace, host)
        panel.build(parent="hierarchy")
        self.addCleanup(panel.dispose)
        before = self.workspace.state
        host.on_select("b", mode="add")
        self.assertEqual(("a", "b"), self.workspace.state.selected_ids)
        host.on_select("b", mode="toggle")
        self.assertEqual(("a",), self.workspace.state.selected_ids)
        host.on_select("b")
        self.assertEqual(("b",), self.workspace.state.selected_ids)
        self.assertEqual(before.preview_generation, self.workspace.state.preview_generation)
        self.assertEqual(before.can_undo, self.workspace.state.can_undo)

    def test_preview_callback_modes_reveal_clicked_target(self):
        host = FakePreviewSelectionHost()
        surface = DesignerPreviewSelectionSurface(self.workspace, host)
        surface.build(parent="preview")
        self.addCleanup(surface.dispose)
        host.on_select("b", mode="add")
        self.workspace.collapse_hierarchy_node("inner")
        host.on_select("b", mode="toggle")
        self.assertEqual(("a",), self.workspace.state.selected_ids)
        self.assertEqual("b", self.workspace.state.focused_id)
        self.assertIn("inner", self.workspace.state.expanded_ids)
        host.on_select("c")
        self.assertEqual(("c",), self.workspace.state.selected_ids)

    def test_group_commands_disabled_and_revalidated_on_dispatch(self):
        shell = DesignerShellCommands(self.workspace)
        shell.dispatch(DESIGNER_COPY_COMMAND)
        self.workspace.set_selected_property("label", "Changed")
        self.add_b()
        before = self.workspace.session.snapshot
        for key in (DESIGNER_COPY_COMMAND, DESIGNER_PASTE_COMMAND, DESIGNER_DUPLICATE_COMMAND,
                    DESIGNER_REMOVE_COMMAND, DESIGNER_MOVE_UP_COMMAND, DESIGNER_MOVE_DOWN_COMMAND):
            self.assertFalse(shell.command(key).enabled)
            with self.assertRaises(RuntimeError):
                shell.dispatch(key)
        self.assertIs(before, self.workspace.session.snapshot)
        self.assertTrue(shell.command(DESIGNER_UNDO_COMMAND).enabled)
        self.assertTrue(shell.command(DESIGNER_REVEAL_SELECTION_COMMAND).enabled)
        self.workspace.select_node("b")
        self.assertTrue(shell.command(DESIGNER_COPY_COMMAND).enabled)

    def test_inspector_primary_read_only_and_stale_callbacks_refused(self):
        host = FakeInspectorPanelHost()
        panel = DesignerInspectorPanel(self.workspace, host)
        panel.build(parent="inspector")
        self.addCleanup(panel.dispose)
        self.add_b()
        panel.refresh()
        self.assertEqual("b", panel.state.node_id)
        self.assertIn("primary of 2; read-only", panel.state.type_label)
        self.assertEqual("B", panel.state.row("label").value)
        self.assertEqual(0, panel.state.editable_count)
        self.assertEqual(0, panel.state.clearable_count)
        before = self.workspace.session.snapshot
        for callback, args in ((host.on_set, ("b", "label", "Wrong")),
                               (host.on_clear, ("b", "layout.width")),
                               (host.on_reset, ("b",)),
                               (host.on_scrub_base, ("b", "layout.width")),
                               (host.on_scrub_preview, ("b", "layout.width", 300))):
            with self.assertRaises(ValueError):
                callback(*args)
        self.assertIs(before, self.workspace.session.snapshot)
        self.assertFalse(self.workspace.preview_host.has_preview_draft)
        self.workspace.select_node("b")
        panel.refresh()
        self.assertTrue(panel.state.row("label").can_edit)

    def test_hierarchy_drag_refused_for_multiple_members(self):
        host = FakeHierarchyPanelHost()
        panel = DesignerHierarchyPanel(self.workspace, host)
        self.add_b()
        before = self.workspace.session.snapshot
        self.assertFalse(panel.can_reparent("a", "inner"))
        with self.assertRaises(ValueError):
            panel.reparent("a", "inner")
        self.assertIs(before, self.workspace.session.snapshot)
        self.workspace.select_node("a")
        self.assertTrue(panel.can_reparent("a", "inner"))

    def test_resize_disabled_and_stale_release_refused_for_group(self):
        surface = DesignerPreviewResizeSurface(self.workspace, RecordingResizeHost())
        self.assertIsNotNone(surface.target)
        self.add_b()
        self.assertIsNone(surface.target)
        before = self.workspace.session.snapshot
        with self.assertRaises(RuntimeError):
            surface.resize("b", 300, 100)
        self.assertIs(before, self.workspace.session.snapshot)
        self.workspace.select_node("b")
        self.assertEqual("b", surface.target.node_id)


if __name__ == "__main__":
    unittest.main()
