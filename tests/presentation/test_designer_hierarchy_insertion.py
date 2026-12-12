"""Regression coverage for reconstructed post-v0.5.1 T13 insertion."""
import unittest
from app.framework.components import Button, ControlColumn, ControlGrid, Label, PositionedPanel, positioned
from app.framework.designer import DesignerIdentityMap, capture_component_tree
from app.framework.designer_hierarchy_drag import plan_hierarchy_drop
from app.framework.designer_hierarchy_panel import DesignerHierarchyPanel
from app.framework.designer_structure import locate_designer_node
from app.framework.designer_workspace import DesignerWorkspace
from tests.presentation.test_designer_hierarchy_drag import _DragHost


def snapshot(root, *pairs):
    ids = DesignerIdentityMap(prefix="insertion")
    ids.bind(root, "root")
    for obj, key in pairs:
        ids.bind(obj, key)
    return capture_component_tree(root, identities=ids)


class HierarchyInsertionTests(unittest.TestCase):
    def setUp(self):
        a, b, c = Button("A"), Button("B"), Button("C")
        self.snap = snapshot(ControlColumn((a,b,c)), (a,"a"),(b,"b"),(c,"c"))
        self.workspace = DesignerWorkspace.create(self.snap)
        self.addCleanup(self.workspace.close)
        self.errors = []
        self.panel = DesignerHierarchyPanel(self.workspace, _DragHost(), on_error=self.errors.append)
        self.panel.build(parent="hierarchy")
        self.addCleanup(self.panel.dispose)

    def order(self):
        return [child.node.node_id for child in self.workspace.session.snapshot.root.children]

    def test_before_from_later_index(self):
        self.assertTrue(self.panel.reparent("c", "a", "before"))
        self.assertEqual(["c", "a", "b"], self.order())

    def test_after_from_earlier_index(self):
        self.assertTrue(self.panel.reparent("a", "c", "after"))
        self.assertEqual(["b", "c", "a"], self.order())

    def test_before_from_earlier_index(self):
        self.assertTrue(self.panel.reparent("a", "c", "before"))
        self.assertEqual(["b", "a", "c"], self.order())

    def test_after_from_later_index(self):
        self.assertTrue(self.panel.reparent("c", "a", "after"))
        self.assertEqual(["a", "c", "b"], self.order())

    def test_noop_is_not_eligible_and_creates_no_history(self):
        self.assertFalse(self.panel.can_reparent("a", "b", "before"))
        self.assertFalse(self.panel.reparent("a", "b", "before"))
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertIs(self.snap, self.workspace.session.snapshot)

    def test_reorder_one_transaction_with_selection_and_undo_redo(self):
        self.assertTrue(self.panel.reparent("a", "c", "after"))
        self.assertEqual("a", self.workspace.state.selected_id)
        self.assertEqual("a", self.workspace.state.focused_id)
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertTrue(self.workspace.undo())
        self.assertEqual(["a", "b", "c"], self.order())
        self.assertTrue(self.workspace.redo())
        self.assertEqual(["b", "c", "a"], self.order())

    def test_invalid_positions_root_and_missing_rejected(self):
        for args in (("root","a","before"),("a","root","after"),
                     ("a","a","before"),("a","missing","after"),("a","b","other")):
            with self.subTest(args=args):
                self.assertFalse(self.panel.can_reparent(*args))
                self.assertFalse(self.panel.reparent(*args))
        self.assertEqual(0,self.workspace.session.undo_depth)

    def test_hover_is_document_preview_and_selection_neutral(self):
        before = self.workspace.state
        self.assertTrue(self.panel.can_reparent("a", "c", "after"))
        self.assertEqual(before, self.workspace.state)
        self.assertIs(self.snap, self.workspace.session.snapshot)
        self.assertEqual(0,self.workspace.session.undo_depth)

    def test_active_preview_draft_refuses_drop(self):
        self.workspace.select_and_focus_node("a")
        self.assertTrue(self.workspace.preview_selected_property("label", "Draft"))
        self.assertFalse(self.panel.can_reparent("a", "c", "after"))
        self.assertFalse(self.panel.reparent("a", "c", "after"))
        self.assertTrue(self.workspace.preview_host.has_preview_draft)
        self.assertEqual(0,self.workspace.session.undo_depth)

    def test_cross_parent_adjacent_insert(self):
        a,b,c = Button("A"),Button("B"),Button("C")
        left,right = ControlColumn((a,)), ControlColumn((b,c))
        snap = snapshot(ControlColumn((left,right)),(left,"left"),(right,"right"),(a,"a"),(b,"b"),(c,"c"))
        plan = plan_hierarchy_drop(snap,"a","b","after")
        self.assertEqual(("right","children",1),(plan.parent_id,plan.slot,plan.index))
        w = DesignerWorkspace.create(snap); self.addCleanup(w.close)
        panel = DesignerHierarchyPanel(w,_DragHost()); panel.build(parent="hierarchy"); self.addCleanup(panel.dispose)
        self.assertTrue(panel.reparent("a","b","after"))
        self.assertEqual(["b","a","c"],[x.node.node_id for x in w.session.node("right").children])
        self.assertEqual(1,w.session.undo_depth)

    def test_cross_parent_complex_relationship_rejected(self):
        a,b = Label("A"),Label("B")
        grid = ControlGrid(((b,),))
        snap = snapshot(ControlColumn((a,grid)),(a,"a"),(grid,"grid"),(b,"b"))
        with self.assertRaisesRegex(ValueError,"explicit relationship metadata"):
            plan_hierarchy_drop(snap,"a","b","before")

    def test_descendant_adjacency_rejected(self):
        a = Label("A"); inner = ControlColumn((a,))
        snap = snapshot(ControlColumn((inner,)),(inner,"inner"),(a,"a"))
        with self.assertRaisesRegex(ValueError,"own subtree"):
            plan_hierarchy_drop(snap,"inner","a","before")

    def test_positioned_siblings_preserve_metadata(self):
        a,b = Label("A"),Label("B")
        root = PositionedPanel((positioned(a,x=4,y=5),positioned(b,x=9,y=10)))
        snap = snapshot(root,(a,"a"),(b,"b"))
        w = DesignerWorkspace.create(snap); self.addCleanup(w.close)
        panel = DesignerHierarchyPanel(w,_DragHost()); panel.build(parent="hierarchy"); self.addCleanup(panel.dispose)
        old = locate_designer_node(snap,"a")
        self.assertTrue(panel.reparent("a","b","after"))
        new = locate_designer_node(w.session.snapshot,"a")
        self.assertEqual((old.slot,old.metadata),(new.slot,new.metadata))
        self.assertEqual(1,new.index)

    def test_into_legacy_compatibility(self):
        self.assertTrue(self.panel.reparent("a","root"))
        self.assertEqual(["b","c","a"],self.order())
