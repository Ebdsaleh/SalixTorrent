"""Semantic multi-selection: stable IDs, primary compatibility and history neutrality."""
from __future__ import annotations

import unittest

from app.framework.components import Button, ControlColumn
from app.framework.designer import DesignerIdentityMap, capture_component_tree
from app.framework.designer_editing import DesignerEditSession
from app.framework.designer_selection import DesignerSelectionModel, DesignerSelectionState
from app.framework.designer_workspace import DesignerWorkspace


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


if __name__ == "__main__":
    unittest.main()
