"""Alignment edits preserve the existing document/preview/history authority."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from app.framework.components import Button, ControlColumn, ControlLayout, PositionedPanel, anchored, positioned
from app.framework.designer import DesignerChild, DesignerIdentityMap, DesignerNode, DesignerSnapshot, capture_component_tree
from app.framework.designer_alignment import AlignDesignerNodes
from app.framework.designer_structure import locate_designer_node
from app.framework.designer_workspace import DesignerWorkspace


def fixture(*, a_width=30, b_width=40, a_x=10, b_x=80, use_anchor=False):
    a = Button("A", layout=ControlLayout(width=a_width, height=15))
    b = Button("B", layout=ControlLayout(width=b_width, height=24))
    c = Button("C", layout=ControlLayout(width=21, height=20))
    first = anchored(a) if use_anchor else positioned(a, x=a_x, y=20, margin=(2, 3, 4, 5), affects_layout=False)
    root = PositionedPanel((first, positioned(c, x=40, y=45), positioned(b, x=b_x, y=90, margin=4)))
    ids = DesignerIdentityMap(prefix="alignment")
    for node, key in ((root, "root"), (a, "a"), (b, "b"), (c, "c")):
        ids.bind(node, key)
    return capture_component_tree(root, identities=ids)


def placement(snapshot, node):
    return locate_designer_node(snapshot, node).metadata["placement"]


class DesignerAlignmentTests(unittest.TestCase):
    def test_all_six_modes_with_primary_reference_and_margins(self):
        before = fixture()
        for mode, axis, a_value, c_value in (
            ("left", "x", 82, 84),
            ("horizontal_center", "x", 87, 93),
            ("right", "x", 92, 103),
            ("top", "y", 91, 94),
            ("vertical_center", "y", 95, 96),
            ("bottom", "y", 100, 98),
        ):
            with self.subTest(mode=mode):
                after = AlignDesignerNodes(("a", "c", "b"), mode).apply(before)
                self.assertEqual(a_value, placement(after, "a")[axis])
                self.assertEqual(c_value, placement(after, "c")[axis])
                self.assertEqual(placement(before, "b"), placement(after, "b"))
                other = "y" if axis == "x" else "x"
                for node in ("a", "c"):
                    self.assertEqual(placement(before, node)[other], placement(after, node)[other])
                self.assertEqual([c.node.node_id for c in before.root.children],
                                 [c.node.node_id for c in after.root.children])

    def test_preserves_children_properties_metadata_and_source(self):
        before = fixture()
        after = AlignDesignerNodes(("a", "b"), "left").apply(before)
        self.assertEqual(before.root.properties, after.root.properties)
        self.assertEqual(before.types, after.types)
        for old, new in zip(before.root.children, after.root.children):
            self.assertEqual(old.node, new.node)
            self.assertEqual(old.slot, new.slot)
        self.assertEqual([2, 3, 4, 5], placement(after, "a")["margin"])
        self.assertFalse(placement(after, "a")["affects_layout"])
        self.assertEqual(10, placement(before, "a")["x"])
        self.assertEqual(placement(before, "c"), placement(after, "c"))

    def test_noop_returns_original_snapshot(self):
        command = AlignDesignerNodes(("a", "b"), "left")
        after = command.apply(fixture())
        self.assertIs(after, command.apply(after))

    def test_rejects_missing_root_duplicate_and_unknown_alignment(self):
        snap = fixture()
        for ids in ((), ("a",), ("a", "a"), "ab"):
            with self.subTest(ids=ids), self.assertRaises((ValueError, TypeError)):
                AlignDesignerNodes(ids, "left")
        with self.assertRaises(ValueError):
            AlignDesignerNodes(("a", "b"), "diagonal")
        with self.assertRaises(KeyError):
            AlignDesignerNodes(("a", "missing"), "left").apply(snap)
        with self.assertRaises(ValueError):
            AlignDesignerNodes(("root", "b"), "left").apply(snap)

    def test_rejects_flow_and_different_positioned_parents(self):
        a, b = Button("A"), Button("B")
        ids = DesignerIdentityMap(prefix="flow")
        ids.bind(a, "a")
        ids.bind(b, "b")
        for root in (ControlColumn((a, b)), ControlColumn((PositionedPanel((positioned(a),)),
                                                           PositionedPanel((positioned(b),))))):
            with self.assertRaisesRegex(ValueError, "siblings"):
                AlignDesignerNodes(("a", "b"), "left").apply(capture_component_tree(root, identities=ids))

    def test_rejects_anchored_relationship(self):
        with self.assertRaisesRegex(ValueError, "fixed placement"):
            AlignDesignerNodes(("a", "b"), "left").apply(fixture(use_anchor=True))

    def test_unknown_dimension_allowed_only_for_leading_edge(self):
        for width in ("auto", "fill"):
            snap = fixture(a_width=width)
            self.assertEqual(82, placement(AlignDesignerNodes(("a", "b"), "left").apply(snap), "a")["x"])
            for mode in ("horizontal_center", "right"):
                with self.assertRaisesRegex(ValueError, "explicit positive layout.width"):
                    AlignDesignerNodes(("a", "b"), mode).apply(snap)

    def test_negative_origin_rejects_whole_command(self):
        snap = fixture(a_width=200, b_width=10, b_x=5)
        with self.assertRaisesRegex(ValueError, "negative"):
            AlignDesignerNodes(("c", "a", "b"), "right").apply(snap)
        self.assertEqual(40, placement(snap, "c")["x"])

    def test_refuses_noncanonical_placement_without_normalising(self):
        snap = fixture()
        first = snap.root.children[0]
        raw = {**first.metadata["placement"], "x": 10.0}
        malformed = DesignerChild(first.slot, first.node, {"placement": raw})
        root = DesignerNode(snap.root.node_id, snap.root.type_key, snap.root.properties,
                            (malformed, *snap.root.children[1:]))
        changed = DesignerSnapshot(root, snap.types)
        with self.assertRaisesRegex(ValueError, "integer placement"):
            AlignDesignerNodes(("a", "b"), "left").apply(changed)
        self.assertIsInstance(placement(changed, "a")["x"], float)

    def test_changed_selection_uses_current_primary_and_refuses_single_target(self):
        w = self.workspace()
        w.select_node("a")
        with self.assertRaisesRegex(ValueError, "two distinct"):
            w.align_selected("left")
        self.assertEqual(0, w.session.undo_depth)
        w.select_node("b", mode="add")
        w.select_node("a", mode="add")
        self.assertTrue(w.align_selected("left"))
        self.assertEqual(8, placement(w.session.snapshot, "b")["x"])
        self.assertEqual(10, placement(w.session.snapshot, "a")["x"])

    def workspace(self, snap=None):
        workspace = DesignerWorkspace.create(snap or fixture())
        self.addCleanup(workspace.close)
        workspace.select_node("a", focus=True)
        workspace.select_node("c", mode="add")
        workspace.select_node("b", mode="add")
        return workspace

    def test_workspace_align_is_one_checked_edit_and_preserves_selection(self):
        w = self.workspace()
        before = w.session.snapshot
        generation = w.state.preview_generation
        self.assertTrue(w.align_selected("left"))
        after = w.session.snapshot
        self.assertEqual(1, w.session.undo_depth)
        self.assertEqual("Align left", w.state.undo_label)
        self.assertEqual(generation + 1, w.state.preview_generation)
        self.assertEqual(after, w.preview_host.preview.source_snapshot)
        self.assertEqual(("a", "c", "b"), w.state.selected_ids)
        self.assertEqual("a", w.state.focused_id)
        self.assertEqual("b", w.state.selected_id)
        self.assertTrue(w.undo())
        self.assertEqual(before, w.session.snapshot)
        self.assertTrue(w.redo())
        self.assertEqual(after, w.session.snapshot)
        self.assertEqual(("a", "c", "b"), w.state.selected_ids)

    def test_noop_does_not_rebuild_or_add_history(self):
        w = self.workspace()
        self.assertTrue(w.align_selected("left"))
        before = w.state
        self.assertFalse(w.align_selected("left"))
        self.assertEqual(before.preview_generation, w.state.preview_generation)
        self.assertEqual(1, w.session.undo_depth)

    def test_preview_prepare_failure_is_atomic(self):
        w = self.workspace()
        before = w.session.snapshot
        generation = w.state.preview_generation
        with patch.object(w.preview_host, "_prepare", side_effect=RuntimeError("candidate failed")):
            with self.assertRaisesRegex(RuntimeError, "candidate failed"):
                w.align_selected("top")
        self.assertIs(before, w.session.snapshot)
        self.assertEqual(0, w.session.undo_depth)
        self.assertEqual(generation, w.state.preview_generation)
        self.assertEqual(("a", "c", "b"), w.state.selected_ids)

    def test_active_draft_is_refused_without_discarding_it(self):
        w = self.workspace()
        w.preview_selected_property("label", "Draft")
        before = w.session.snapshot
        generation = w.state.preview_generation
        with self.assertRaisesRegex(ValueError, "draft"):
            w.align_selected("left")
        self.assertIs(before, w.session.snapshot)
        self.assertTrue(w.preview_host.has_preview_draft)
        self.assertEqual(generation, w.state.preview_generation)


if __name__ == "__main__":
    unittest.main()
