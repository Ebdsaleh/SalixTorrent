"""Simulated Dear PyGui multi-selection through the real workspace presenters."""
from contextlib import contextmanager
import unittest

from app.engine.designer_hierarchy_panel_hosts.dearpygui import DearPyGuiDesignerHierarchyPanelHost
from app.engine.designer_preview_pointer_arbiter import DearPyGuiDesignerPreviewPointerArbiter
from app.engine.designer_preview_selection_hosts.dearpygui import DearPyGuiDesignerPreviewSelectionHost
from app.engine.designer_preview_resize_hosts.dearpygui import DearPyGuiDesignerPreviewResizeHost
from app.framework.designer_hierarchy_panel import DesignerHierarchyPanel
from app.framework.designer_preview_resize import DesignerPreviewResizeTarget
from app.framework.designer_preview_selection import DesignerPreviewSelectionSurface
from app.framework.designer_workspace import DesignerWorkspace
from tests.presentation.test_designer_dpg_palette_drag import SimulatedDPG
from tests.presentation.test_designer_multi_selection import snapshot
from tests.presentation.test_designer_preview_resize import _NativePreviewComponent


class SelectionDPG(SimulatedDPG):
    def __init__(self):
        super().__init__()
        self.context = []
        self.payloads = {}
        self.colours = {}

    @contextmanager
    def group(self, parent, **kwargs):
        self.context.append(self.item(parent))
        try:
            yield self.context[-1]
        finally:
            self.context.pop()

    def add_button(self, parent=None, **kwargs):
        return super().add_button(parent or self.context[-1], **kwargs)

    add_selectable = add_button

    def add_spacer(self, **kwargs):
        return self.item(self.context[-1])

    def add_text(self, text, parent=None):
        return self.item(parent or self.context[-1])

    @contextmanager
    def drag_payload(self, parent, drag_data, **kwargs):
        item = self.item(parent)
        self.payloads[item] = drag_data
        self.context.append(item)
        try:
            yield item
        finally:
            self.context.pop()

    def delete_item(self, item, children_only=False):
        if not children_only:
            self.payloads.pop(item, None)
            self.colours.pop(item, None)
        super().delete_item(item, children_only=children_only)

    def draw_rectangle(self, minimum, maximum, **kwargs):
        item = super().draw_rectangle(minimum, maximum, **kwargs)
        self.colours[item] = kwargs["color"]
        return item


class DPGMultiSelectionTests(unittest.TestCase):
    def setUp(self):
        self.dpg = SelectionDPG()
        self.workspace = DesignerWorkspace.create(snapshot())
        self.addCleanup(self.workspace.close)
        self.workspace.expand_hierarchy_node("inner")
        self.arbiter = DearPyGuiDesignerPreviewPointerArbiter()
        self.hierarchy_host = DearPyGuiDesignerHierarchyPanelHost()
        self.preview_host = DearPyGuiDesignerPreviewSelectionHost(pointer_arbiter=self.arbiter)
        self.hierarchy_host._dpg = self.preview_host._dpg = lambda: self.dpg
        self.mount = self.dpg.item()
        self.items = {"root": self.dpg.item(self.mount)}
        self.items["inner"] = self.dpg.item(self.items["root"])
        self.items["a"] = self.dpg.item(self.items["root"])
        self.items["b"] = self.dpg.item(self.items["inner"])
        self.items["c"] = self.dpg.item(self.items["inner"])
        for node, bounds in {"root": ((0, 0), (200, 200)), "inner": ((90, 0), (180, 180)),
                             "a": ((10, 10), (80, 40)), "b": ((100, 20), (200, 60)),
                             "c": ((100, 80), (170, 100))}.items():
            self.dpg.rects[self.items[node]] = bounds
        self.dpg.rects[self.mount] = ((0, 0), (160, 150))
        self.preview_host._target_item = lambda target: self.items[target.node_id]
        self.hierarchy = DesignerHierarchyPanel(self.workspace, self.hierarchy_host,
                                                 on_change=lambda: self.preview.refresh())
        self.preview = DesignerPreviewSelectionSurface(self.workspace, self.preview_host,
                                                       on_change=lambda _: self.hierarchy.refresh())
        self.hb = self.hierarchy.build(parent=self.dpg.item())
        self.pb = self.preview.build(parent=self.mount)
        self.addCleanup(self.hierarchy.dispose)
        self.addCleanup(self.preview.dispose)

    def press_row(self, node, keys=()):
        self.dpg.keys_down = set(keys)
        item = self.hb.rows[node]
        self.dpg.hovered = {item}
        self.dpg.clicks[0]()
        return item, self.dpg.buttons[item]

    def click_row(self, node, keys=()):
        item, spec = self.press_row(node, keys)
        self.dpg.keys_down.clear()  # modifiers may be released before callback
        spec["callback"](item, True, spec["user_data"])

    def press_preview(self, node, keys=()):
        self.dpg.keys_down = set(keys)
        self.dpg.hovered = {self.items[node], self.items["root"]}
        lo, hi = self.dpg.rects[self.items[node]]
        self.dpg.mouse = ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2)
        for callback in self.dpg.mouse_down:
            callback()

    def release(self):
        for callback in self.dpg.mouse_release:
            callback()

    def test_hierarchy_modifier_routing_and_membership(self):
        self.click_row("a")
        self.click_row("b", (self.dpg.mvKey_RShift,))
        self.assertEqual(("a", "b"), self.workspace.state.selected_ids)
        a, b = (self.dpg.buttons[self.hb.rows[n]] for n in ("a", "b"))
        self.assertTrue(a["default_value"] and b["default_value"])
        self.assertIn("[Selected]", a["label"])
        self.assertIn("[Primary]", b["label"])
        self.click_row("b", (self.dpg.mvKey_LShift, self.dpg.mvKey_RControl))
        self.assertEqual(("a",), self.workspace.state.selected_ids)
        self.click_row("a", (self.dpg.mvKey_LControl,))
        self.assertEqual((), self.workspace.state.selected_ids)
        self.assertEqual(0, self.workspace.session.undo_depth)

    def test_group_origin_including_hidden_members_has_no_drag_payload(self):
        self.workspace.select_node("a")
        self.workspace.select_node("b", mode="add")
        self.workspace.collapse_hierarchy_node("inner")
        self.hierarchy.refresh()
        self.assertNotIn("b", self.hb.rows)
        self.assertEqual({}, self.dpg.payloads)
        self.press_row("a")
        target = self.hb.rows["inner"]
        self.dpg.buttons[target]["drop_callback"](target, "a", "inner")
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.click_row("a")
        self.assertEqual(("a",), self.workspace.state.selected_ids)
        self.assertIn("a", self.dpg.payloads.values())

    def test_modified_press_cannot_drop_even_after_modifier_released(self):
        self.click_row("a")
        self.press_row("a", (self.dpg.mvKey_LShift,))
        self.dpg.keys_down.clear()
        target = self.hb.rows["inner"]
        self.dpg.buttons[target]["drop_callback"](target, "a", "inner")
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.press_row("a")
        self.dpg.buttons[target]["drop_callback"](target, "a", "inner")
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.workspace.undo()
        self.assertEqual(0, self.workspace.session.undo_depth)

    def test_repo_native_hierarchy_drag_diagnostics_report_dispatch(self):
        events = []
        self.hierarchy_host._diagnostics = (
            lambda event, **fields: events.append((event, fields))
        )
        self.press_row("a")
        target = next(item for item, spec in self.dpg.buttons.items()
                      if spec.get("user_data") == ("b", "before"))
        self.dpg.buttons[target]["drop_callback"](target, "a", None)
        names = [event for event, _fields in events]
        self.assertIn("hierarchy.mouse_press", names)
        self.assertIn("hierarchy.drop_dispatch", names)
        self.assertIn("hierarchy.drop_result", names)
        self.assertEqual(1, self.workspace.session.undo_depth)

    def test_native_drop_without_user_data_resolves_registered_destination(self):
        for position, expected in (
            ("before", ["a", "b", "c"]),
            ("after", ["b", "a", "c"]),
            ("into", ["b", "c", "a"]),
        ):
            with self.subTest(position=position):
                self.press_row("a")
                if position == "into":
                    target = self.hb.rows["inner"]
                else:
                    target = next(item for item, spec in self.dpg.buttons.items()
                                  if spec.get("user_data") == ("b", position))
                callback = self.dpg.buttons[target]["drop_callback"]
                callback(target, "a", None)
                self.assertEqual(expected, [child.node.node_id for child in
                                            self.workspace.session.node("inner").children])
                self.assertEqual(1, self.workspace.session.undo_depth)
                callback(target, "a", None)
                self.assertEqual(1, self.workspace.session.undo_depth)
                self.assertTrue(self.workspace.undo())
                self.hierarchy.refresh()

    def test_native_drop_ignores_callback_user_data_and_rejects_foreign_sender(self):
        self.press_row("a")
        target = next(item for item, spec in self.dpg.buttons.items()
                      if spec.get("user_data") == ("b", "before"))
        callback = self.dpg.buttons[target]["drop_callback"]
        foreign = self.dpg.item()
        callback(foreign, "a", ("b", "before"))
        self.assertEqual(0, self.workspace.session.undo_depth)
        callback(target, "a", None)  # rejected press cannot be reused
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.press_row("a")
        callback(target, "a", ("c", "after"))
        self.assertEqual(["a", "b", "c"], [child.node.node_id for child in
                                         self.workspace.session.node("inner").children])
        self.assertEqual(1, self.workspace.session.undo_depth)

    def test_stale_row_and_drop_callbacks_retired(self):
        item, spec = self.press_row("a")
        target = self.hb.rows["inner"]
        drop = self.dpg.buttons[target]["drop_callback"]
        self.hierarchy.refresh()
        spec["callback"](item, True, "a")
        drop(target, "a", "inner")
        self.assertEqual((), self.workspace.state.selected_ids)
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.hierarchy.dispose()
        spec["callback"](item, True, "a")
        self.assertEqual((), self.workspace.state.selected_ids)

    def test_preview_held_press_toggles_only_once_and_refreshes_hierarchy(self):
        self.press_preview("a")
        self.release()
        self.press_preview("b", (self.dpg.mvKey_LShift,))
        self.release()
        self.assertEqual(("a", "b"), self.workspace.state.selected_ids)
        self.press_preview("b", (self.dpg.mvKey_RControl,))
        self.press_preview("b", (self.dpg.mvKey_RControl,))
        self.assertEqual(("a",), self.workspace.state.selected_ids)
        self.release()
        self.press_preview("a", (self.dpg.mvKey_RControl,))
        self.release()
        self.assertEqual((), self.workspace.state.selected_ids)
        self.assertEqual(0, self.workspace.session.undo_depth)

    def test_clipped_outlines_update_and_clear_without_disturbing_drop(self):
        self.click_row("a")
        self.click_row("b", (self.dpg.mvKey_LShift,))
        draws = self.pb.metadata["selection_draws"]
        a, b = (draws[node][0] for node in ("a", "b"))
        self.assertEqual(((100, 20), (160, 60)), self.dpg.drawn[b])
        self.assertNotEqual(self.dpg.colours[a], self.dpg.colours[b])
        self.preview_host.highlight_drop(self.pb, "root")
        drop = self.pb.metadata["drop_draw"]
        self.preview_host.refresh_highlights(self.pb)
        self.assertEqual(b, draws["b"][0])
        self.dpg.rects[self.mount] = ((0, 0), (130, 150))
        self.preview_host.refresh_highlights(self.pb)
        self.assertNotIn(b, self.dpg.drawn)
        self.assertEqual(((100, 20), (130, 60)), self.dpg.drawn[draws["b"][0]])
        self.dpg.hidden.add(self.items["inner"])
        self.preview_host.refresh_highlights(self.pb)
        self.assertEqual({"a"}, set(draws))
        self.assertIn(drop, self.dpg.drawn)
        self.preview.dispose()
        self.assertEqual({}, self.dpg.drawn)

    def test_blocked_press_cannot_take_over_after_palette_cancels(self):
        self.arbiter.begin_palette_drag()
        self.press_preview("a", (self.dpg.mvKey_LControl,))
        self.arbiter.end_palette_drag()
        self.press_preview("a", (self.dpg.mvKey_LControl,))
        self.assertEqual((), self.workspace.state.selected_ids)
        self.release()
        self.press_preview("a", (self.dpg.mvKey_LControl,))
        self.assertEqual(("a",), self.workspace.state.selected_ids)

    def test_resize_cannot_take_over_press_after_selection_changes(self):
        host = DearPyGuiDesignerPreviewResizeHost(pointer_arbiter=self.arbiter)
        host._dpg = lambda: self.dpg
        binding = host.build(None, parent=self.mount, on_resize=lambda *_: True)
        self.addCleanup(host.dispose, binding)
        # Worst ordering: selection dispatch refreshes the resize handle before
        # the resize callback receives the very same pointer-down.
        self.dpg.hovered = {self.items["a"]}
        self.dpg.mouse = (75, 35)
        self.dpg.mouse_down[0]()
        target = DesignerPreviewResizeTarget("a", _NativePreviewComponent(self.items["a"]),
                                              70, 30, True, True)
        host.update(binding, target)
        left, top, right, bottom = binding.metadata["handle_bounds"]
        self.dpg.mouse = ((left + right) / 2, (top + bottom) / 2)
        self.dpg.mouse_down[1]()
        self.assertFalse(self.arbiter.resizing)
        for callback in self.dpg.mouse_down:
            callback()
        self.assertFalse(self.arbiter.resizing)
        self.release()
        for callback in self.dpg.mouse_down:
            callback()
        self.assertTrue(self.arbiter.resizing)
        self.release()


if __name__ == "__main__":
    unittest.main()
