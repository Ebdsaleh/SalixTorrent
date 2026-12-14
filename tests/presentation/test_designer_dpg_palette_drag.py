"""Simulated Dear PyGui palette event and exact clipped-target regressions."""
import unittest
from dataclasses import replace

from app.engine.designer_component_palette_hosts.dearpygui import DearPyGuiDesignerComponentPaletteHost
from app.engine.designer_dpg_drop_geometry import clipped_rect, contains
from app.engine.designer_palette_preview_drag import PalettePreviewDrag
from app.engine.designer_preview_pointer_arbiter import DearPyGuiDesignerPreviewPointerArbiter
from app.engine.designer_preview_resize_hosts.dearpygui import DearPyGuiDesignerPreviewResizeHost
from app.engine.designer_preview_selection_hosts.dearpygui import DearPyGuiDesignerPreviewSelectionHost
from app.framework.components import Button, ControlColumn
from app.framework.designer import DesignerIdentityMap, capture_component_tree
from app.framework.designer_component_palette import DesignerComponentPalette
from app.framework.designer_component_placement import DesignerComponentPlacementSurface
from app.framework.designer_preview_resize import DesignerPreviewResizeTarget
from app.framework.designer_preview_selection import DesignerPreviewSelectionTarget
from app.framework.designer_workspace import DesignerWorkspace
from tests.presentation.test_designer_component_placement import FakePlacementHost
from tests.presentation.test_designer_preview_resize import _FakeDearPyGui, _NativePreviewComponent


class SimulatedDPG(_FakeDearPyGui):
    mvKey_Escape = 9

    def __init__(self):
        super().__init__()
        self.parents, self.buttons = {}, {}
        self.hidden, self.invisible = set(), set()
        self.missing_visibility, self.visibility_queries = set(), []
        self.clicks, self.escapes = [], []

    def item(self, parent=None, **kwargs):
        item = self._id()
        self.parents[item] = parent
        return item

    add_child_window = add_group = add_collapsing_header = add_separator = item

    def add_text(self, text, parent):
        return self.item(parent)

    def add_button(self, parent, **kwargs):
        item = self.item(parent)
        self.buttons[item] = kwargs
        return item

    def get_item_parent(self, item):
        return self.parents.get(item)

    def draw_text(self, position, text, **_kwargs):
        item = self._id()
        self.drawn[item] = (tuple(position), text)
        return item

    def is_item_shown(self, item):
        return item not in self.hidden

    def is_item_visible(self, item):
        self.visibility_queries.append(item)
        if item in self.missing_visibility:
            raise KeyError("visible")
        return item not in self.invisible

    def delete_item(self, item, children_only=False):
        for child, parent in tuple(self.parents.items()):
            if parent == item:
                self.delete_item(child)
        if not children_only:
            self.parents.pop(item, None)
            self.buttons.pop(item, None)
            self.rects.pop(item, None)
            super().delete_item(item)

    def add_mouse_click_handler(self, *, callback, **kwargs):
        self.clicks.append(callback)
        return self.item(kwargs.get("parent"))

    def add_key_press_handler(self, *, callback, **kwargs):
        self.escapes.append(callback)
        return self.item(kwargs.get("parent"))


class DPGPaletteDragTests(unittest.TestCase):
    def setUp(self):
        self.dpg = dpg = SimulatedDPG()
        self.arbiter = DearPyGuiDesignerPreviewPointerArbiter()
        self.host = DearPyGuiDesignerComponentPaletteHost(pointer_arbiter=self.arbiter)
        self.selection = DearPyGuiDesignerPreviewSelectionHost(pointer_arbiter=self.arbiter)
        self.resize = DearPyGuiDesignerPreviewResizeHost(pointer_arbiter=self.arbiter)
        for host in (self.host, self.selection, self.resize):
            host._dpg = lambda: dpg
        leaf = Button("Run")
        root = ControlColumn((leaf,))
        ids = DesignerIdentityMap(prefix="dpg")
        ids.bind(root, "root")
        ids.bind(leaf, "leaf")
        self.workspace = DesignerWorkspace.create(capture_component_tree(root, identities=ids))
        self.addCleanup(self.workspace.close)
        self.requests, self.inserts, self.errors, self.selected, self.resized = [], [], [], [], []
        self.palette = DesignerComponentPalette(self.workspace, self.host, on_request=self.requests.append,
                                               component_keys=("control.label",))
        self.placement = DesignerComponentPlacementSurface(self.workspace, FakePlacementHost())
        self.binding = self.palette.build(parent=dpg.item())
        self.mount = dpg.item()
        self.root_item = dpg.item(self.mount)
        self.leaf_item = dpg.item(self.root_item)
        dpg.rects.update({self.mount: ((100, 0), (200, 100)), self.root_item: ((100, 0), (220, 120)),
                          self.leaf_item: ((160, 20), (220, 50)), self.binding.panel: ((0, 0), (90, 100))})
        self.targets = (DesignerPreviewSelectionTarget("root", _NativePreviewComponent(self.root_item), 0, False, False),
                        DesignerPreviewSelectionTarget("leaf", _NativePreviewComponent(self.leaf_item), 1, True, True))
        self.preview = self.selection.build(self.targets, parent=self.mount, on_select=self.selected.append)
        self.resize_binding = self.resize.build(DesignerPreviewResizeTarget("leaf", _NativePreviewComponent(self.leaf_item), 60, 30, True, True), parent=self.mount,
                                                on_resize=lambda *args: self.resized.append(args) or True)
        self.drag = PalettePreviewDrag(self.palette, self.placement,
                                       hit_test=lambda x,y: self.selection.drop_target(self.preview, x,y),
                                       highlight=lambda node: self.selection.highlight_drop(self.preview, node),
                                       on_insert=self.inserts.append, on_error=self.errors.append)
        self.host.enable_drag(self.binding, self.drag)
        self.handle = next(iter(self.binding.metadata["drag_items"]))
        dpg.rects[self.handle] = ((5, 5), (48, 25))
        self.addCleanup(self.palette.dispose)

    def press(self):
        self.dpg.mouse = (10, 10)
        self.dpg.hovered = {self.handle}
        self.dpg.clicks[-1]()

    def move(self, x=125, y=40):
        self.dpg.mouse = (x, y)
        for callback in self.dpg.mouse_move:
            callback()

    def release(self):
        for callback in self.dpg.mouse_release:
            callback()

    def test_repo_native_drag_diagnostics_trace_press_motion_and_commit(self):
        events = []
        self.host._diagnostics = lambda event, **fields: events.append((event, fields))
        self.drag._diagnostics = lambda event, **fields: events.append((event, fields))
        self.press()
        self.move()
        self.release()
        names = [event for event, _fields in events]
        self.assertIn("palette.press", names)
        self.assertIn("palette_drag.plan", names)
        self.assertIn("palette_drag.motion", names)
        self.assertIn("palette_drag.committed", names)
        self.assertIn("palette_drag.release", names)
        self.assertEqual(1, self.workspace.session.undo_depth)

    def test_native_palette_header_and_group_are_not_child_clip_regions(self):
        # The real DPG palette nests every Drag handle below a collapsing
        # header and group. Their native rects can end at the caption row,
        # even while the child button is visible below it.
        group = self.dpg.parents[self.handle]
        header = self.dpg.parents[group]
        body = self.dpg.parents[header]
        self.assertEqual(self.binding.panel, self.dpg.parents[body])
        self.dpg.rects[self.handle] = ((5, 40), (48, 60))
        self.dpg.rects[group] = ((0, 25), (90, 30))
        self.dpg.rects[header] = ((0, 0), (90, 20))
        self.dpg.rects[body] = ((0, 0), (90, 100))
        self.dpg.get_item_info = lambda item: {
            "type": ("mvAppItemType::mvCollapsingHeader" if item == header
                     else "mvAppItemType::mvGroup" if item in (group, body)
                     else "mvAppItemType::mvChildWindow")
        }
        self.assertEqual((5, 40, 48, 60),
                         clipped_rect(self.dpg, self.handle, self.binding.panel))
        self.dpg.mouse = (10, 50)
        self.dpg.hovered = {self.handle}
        self.dpg.clicks[-1]()
        self.assertIsNotNone(self.drag.token)
        self.move()
        self.release()
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertEqual(1, len(self.inserts))
        self.assertFalse(self.arbiter.palette_dragging)

    def test_palette_nonclipping_wrappers_preserve_actual_scroll_and_hidden_guards(self):
        group = self.dpg.parents[self.handle]
        header = self.dpg.parents[group]
        scroll = self.dpg.item(header)
        self.dpg.parents[group] = scroll
        self.dpg.rects[self.handle] = ((5, 40), (48, 60))
        self.dpg.rects[header] = ((0, 0), (90, 20))
        self.dpg.rects[group] = ((0, 25), (90, 30))
        self.dpg.rects[scroll] = ((0, 35), (30, 50))
        self.dpg.get_item_info = lambda item: {
            "type": ("mvAppItemType::mvCollapsingHeader" if item == header
                     else "mvAppItemType::mvGroup" if item == group
                     else "mvAppItemType::mvChildWindow")
        }
        bounds = clipped_rect(self.dpg, self.handle, self.binding.panel)
        self.assertEqual((5, 40, 30, 50), bounds)
        self.assertTrue(contains(bounds, 20, 45))
        self.assertFalse(contains(bounds, 40, 45))
        self.dpg.hidden.add(header)
        self.assertIsNone(clipped_rect(self.dpg, self.handle, self.binding.panel))
        self.dpg.hidden.clear()
        self.dpg.invisible.add(self.handle)
        self.assertIsNone(clipped_rect(self.dpg, self.handle, self.binding.panel))

    def _simulate_sparse_native_mounts(self, *, preview=False):
        palette_mount = self.binding.panel
        mounts = {palette_mount, self.mount} if preview else {palette_mount}
        minimum = self.dpg.get_item_rect_min

        def native_rect_min(item):
            if item in mounts:
                raise KeyError("rect_min")
            return minimum(item)

        self.dpg.get_item_rect_min = native_rect_min
        self.dpg.get_item_info = lambda item: {
            "type": ("mvAppItemType::mvChildWindow" if item in mounts
                     else "mvAppItemType::mvGroup")
        }

    def test_sparse_native_palette_panel_starts_drag_on_verified_hover(self):
        self._simulate_sparse_native_mounts()
        self.assertIsNone(clipped_rect(self.dpg, self.handle, self.binding.panel))
        self.dpg.hovered = {self.handle}
        self.assertEqual((5, 5, 48, 25),
                         clipped_rect(self.dpg, self.handle, self.binding.panel,
                                      native_hover=True))
        self.press()
        self.assertIsNotNone(self.drag.token)
        self.move()
        self.assertIsNotNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertEqual(1, len(self.inserts))
        self.assertEqual([], self.errors)

    def test_sparse_mount_fallback_rejects_unhovered_wrong_type_and_hidden(self):
        self._simulate_sparse_native_mounts()
        self.assertIsNone(clipped_rect(self.dpg, self.handle, self.binding.panel,
                                       native_hover=True))
        self.dpg.hovered = {self.handle}
        self.dpg.get_item_info = lambda _item: {"type": "mvAppItemType::mvGroup"}
        self.assertIsNone(clipped_rect(self.dpg, self.handle, self.binding.panel,
                                       native_hover=True))
        self._simulate_sparse_native_mounts()
        self.dpg.hidden.add(self.binding.panel)
        self.assertIsNone(clipped_rect(self.dpg, self.handle, self.binding.panel,
                                       native_hover=True))
        self.dpg.hidden.clear()
        self.dpg.invisible.add(self.binding.panel)
        self.assertIsNone(clipped_rect(self.dpg, self.handle, self.binding.panel,
                                       native_hover=True))
        self.dpg.invisible.clear()
        self.dpg.hovered.clear()
        self.dpg.mouse = (10, 10)
        self.assertFalse(self.dpg.is_item_hovered(self.handle))
        # The test helper press() deliberately sets hover on the source.
        # Dispatch the real registered native callback directly for this
        # negative case instead of making the handle hovered again.
        self.dpg.clicks[-1]()
        self.assertIsNone(self.drag.token)
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertEqual([], self.inserts)
        self.assertEqual(0, self.workspace.session.undo_depth)

    def test_sparse_preview_mount_keeps_exact_leaf_rejection_and_valid_commit(self):
        self._simulate_sparse_native_mounts(preview=True)
        self.press()
        self.dpg.hovered = {self.leaf_item}
        self.move(190, 30)
        self.assertEqual("leaf", self.selection.drop_target(self.preview, 190, 30))
        self.assertIsNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertEqual([], self.inserts)
        self.assertEqual(0, self.workspace.session.undo_depth)

        self.press()
        self.dpg.hovered = {self.root_item}
        self.move(125, 40)
        self.assertEqual("root", self.selection.drop_target(self.preview, 125, 40))
        self.assertIsNotNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertEqual(1, len(self.inserts))
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertEqual([], self.errors)

    def test_sparse_preview_active_drag_hits_without_native_target_hover(self):
        # Native Dear ImGui keeps the source button active while dragging.
        # During mouse motion it may not mark the preview target hovered.
        self._simulate_sparse_native_mounts(preview=True)
        self.press()
        self.assertTrue(self.arbiter.palette_dragging)
        self.dpg.hovered = {self.handle}
        self.move(125, 40)
        self.assertEqual("root", self.selection.drop_target(self.preview, 125, 40))
        self.assertIsNotNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertEqual(1, len(self.inserts))
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertIsNone(self.selection.drop_target(self.preview, 125, 40))

    def test_sparse_preview_drag_respects_exact_leaf_hidden_and_pointer_bounds(self):
        self._simulate_sparse_native_mounts(preview=True)
        self.assertIsNone(self.selection.drop_target(self.preview, 125, 40))
        self.press()
        self.dpg.hovered = {self.handle}
        self.assertIsNone(clipped_rect(
            self.dpg, self.root_item, self.mount,
            captured_pointer=(99, 40),
        ))
        self.dpg.hidden.add(self.mount)
        self.move(125, 40)
        self.assertIsNone(self.selection.drop_target(self.preview, 125, 40))
        self.dpg.hidden.clear()
        self.move(190, 30)
        self.assertEqual("leaf", self.selection.drop_target(self.preview, 190, 30))
        self.assertIsNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertEqual([], self.inserts)
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertFalse(self.arbiter.palette_dragging)

    def test_palette_source_border_is_immediate_and_clears_after_checked_drop(self):
        self.press()
        metadata = self.binding.metadata
        source = metadata.get("feedback_source_draw")
        self.assertIsNotNone(source)
        self.assertEqual(((5, 5), (48, 25)), self.dpg.drawn[source])
        self.assertIsNone(metadata.get("feedback_cursor_draw"))
        self.assertEqual("pressed", metadata.get("feedback_phase"))
        self.move()
        self.assertEqual("valid", metadata["feedback_phase"])
        self.assertIsNotNone(metadata.get("feedback_cursor_draw"))
        caption = self.dpg.drawn[metadata["feedback_label_draw"]][1]
        self.assertEqual("Drop Label", caption)
        self.assertIsNotNone(self.preview.metadata.get("drop_draw"))
        self.release()
        for key in ("feedback_source_draw", "feedback_cursor_draw",
                    "feedback_label_draw", "feedback_source_bounds"):
            self.assertNotIn(key, metadata)
        self.assertNotIn(source, self.dpg.drawn)
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertEqual(1, len(self.inserts))

    def test_palette_source_outlines_entire_native_row_when_measured(self):
        group = self.dpg.parents[self.handle]
        self.dpg.rects[group] = ((0, 2), (90, 30))
        self.press()
        draw = self.binding.metadata["feedback_source_draw"]
        self.assertEqual(((0, 2), (90, 30)), self.dpg.drawn[draw])
        self.release()
        self.assertNotIn(draw, self.dpg.drawn)
        self.assertEqual(0, self.workspace.session.undo_depth)

    def test_palette_pending_and_invalid_destination_are_visible_but_inert(self):
        self.press()
        metadata = self.binding.metadata
        self.dpg.mouse = (12, 10)
        for callback in self.dpg.mouse_move:
            callback()
        self.assertEqual("pressed", metadata["feedback_phase"])
        self.assertIsNone(metadata.get("feedback_cursor_draw"))
        self.move(190, 30)  # deepest leaf is not a legal container
        self.assertEqual("dragging", metadata["feedback_phase"])
        self.assertIsNotNone(metadata.get("feedback_source_draw"))
        self.assertIsNotNone(metadata.get("feedback_cursor_draw"))
        self.assertEqual("Dragging Label",
                         self.dpg.drawn[metadata["feedback_label_draw"]][1])
        self.assertIsNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertIsNone(metadata.get("feedback_source_draw"))
        self.assertIsNone(metadata.get("feedback_cursor_draw"))
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.assertEqual([], self.inserts)

    def test_palette_visual_feedback_cleans_on_escape_refresh_and_dispose(self):
        self.press()
        self.move()
        metadata = self.binding.metadata
        first_source = metadata.get("feedback_source_draw")
        first_drawlist = metadata["feedback_drawlist"]
        self.dpg.escapes[-1]()
        self.assertNotIn("feedback_source_draw", metadata)
        self.assertNotIn(first_source, self.dpg.drawn)
        self.assertTrue(self.arbiter.palette_dragging)
        self.release()
        self.assertFalse(self.arbiter.palette_dragging)

        self.press()
        self.assertIsNotNone(metadata.get("feedback_source_draw"))
        self.palette.refresh()
        self.assertIsNone(self.drag.token)
        self.assertNotIn("feedback_source_draw", metadata)
        self.release()
        self.palette.dispose()
        self.assertFalse(self.dpg.does_item_exist(first_drawlist))
        self.assertEqual([], self.inserts)

    def test_palette_optional_draw_failure_keeps_checked_drag_functional(self):
        def unavailable_text(*_args, **_kwargs):
            raise RuntimeError("simulated overlay text failure")
        self.dpg.draw_text = unavailable_text
        self.press()
        self.assertIsNotNone(self.drag.token)
        self.move()
        self.assertIsNotNone(self.drag.token)
        self.assertIsNone(self.binding.metadata.get("feedback_source_draw"))
        self.release()
        self.assertEqual(1, len(self.inserts))
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertFalse(self.arbiter.palette_dragging)

    def test_clipped_exact_deepest_target(self):
        self.assertEqual("leaf", self.selection.drop_target(self.preview, 190, 30))
        self.assertIsNone(self.selection.drop_target(self.preview, 205, 30))
        self.assertEqual("root", self.selection.drop_target(self.preview, 125, 40))
        self.assertEqual((160, 20, 200, 50), clipped_rect(self.dpg, self.leaf_item, self.mount))

    def test_hidden_and_foreign_target_not_hit(self):
        self.dpg.hidden.add(self.root_item)
        self.assertIsNone(self.selection.drop_target(self.preview, 190, 30))
        self.dpg.hidden.clear()
        self.dpg.parents[self.root_item] = self.dpg.item()
        self.assertIsNone(self.selection.drop_target(self.preview, 190, 30))

    def test_drag_insertion_feedback_and_one_commit(self):
        self.press()
        self.move()
        draw = self.preview.metadata["drop_draw"]
        self.assertEqual(((100, 0), (200, 100)), self.dpg.drawn[draw])
        self.assertEqual(0, self.workspace.session.undo_depth)
        self.release()
        self.release()
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertEqual(1, len(self.inserts))
        self.assertEqual([], self.requests)
        self.assertEqual([], self.errors)
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertNotIn(draw, self.dpg.drawn)
        self.workspace.undo()
        self.workspace.redo()
        self.assertEqual(1, self.workspace.session.undo_depth)

    def test_leaf_rejected_without_ancestor_fallback(self):
        self.press()
        self.move()
        self.move(190, 30)
        self.assertIsNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertEqual([], self.inserts)
        self.assertFalse(self.placement.state.active)

    def test_release_rehits_without_motion(self):
        self.press()
        self.move()
        self.dpg.mouse = (190, 30)
        self.release()
        self.assertEqual([], self.inserts)

    def test_escape_and_refresh_cancel(self):
        self.press()
        self.move()
        self.dpg.escapes[-1]()
        self.release()
        self.assertFalse(self.arbiter.palette_dragging)
        self.press()
        self.move()
        self.palette.refresh()
        self.release()
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertEqual([], self.inserts)

    def test_stale_generation_cancels(self):
        self.press()
        self.move()
        self.workspace.preview_host.preview_property("leaf", "label", "Draft")
        self.move()
        self.release()
        self.assertEqual([], self.inserts)
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertIsNone(self.preview.metadata.get("drop_draw"))

    def test_palette_blocks_preview_selection_and_resize(self):
        self.press()
        bounds = self.resize_binding.metadata["handle_bounds"]
        self.dpg.mouse = ((bounds[0]+bounds[2])/2, (bounds[1]+bounds[3])/2)
        self.dpg.hovered = {self.leaf_item}
        for callback in self.dpg.mouse_down:
            callback()
        self.assertFalse(self.arbiter.resizing)
        self.assertEqual([], self.selected)
        self.release()
        self.assertEqual([], self.resized)
        self.assertFalse(self.arbiter.palette_dragging)

    def test_cancel_keeps_pointer_reserved_until_release(self):
        self.press()
        self.move()
        self.dpg.escapes[-1]()
        self.assertIsNone(self.drag.token)
        self.assertTrue(self.arbiter.palette_dragging)
        self.dpg.hovered = {self.root_item}
        for callback in self.dpg.mouse_down:
            callback()
        self.assertEqual([], self.selected)
        self.release()
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertEqual([], self.inserts)

    def test_active_placement_refuses_drop(self):
        self.placement.begin(self.palette.request_for("control.label"))
        self.press()
        self.move()
        self.assertIsNone(self.preview.metadata.get("drop_draw"))
        self.release()
        self.assertTrue(self.placement.state.active)
        self.assertEqual([], self.inserts)

    def test_active_resize_denies_palette_press(self):
        self.arbiter.begin_resize("leaf")
        self.press()
        self.assertIsNone(self.drag.token)
        self.assertTrue(self.arbiter.resizing)
        self.assertFalse(self.arbiter.palette_dragging)
        self.arbiter.end_resize()

    def test_click_activation_unchanged_and_drag_handle_has_no_callback(self):
        item = self.binding.items["control.label"]
        button = self.dpg.buttons[item]
        button["callback"](item, None, button["user_data"])
        self.assertEqual("control.label", self.requests[0].component_type_key)
        self.assertNotIn("callback", self.dpg.buttons[self.handle])
        self.press()
        self.release()
        self.assertEqual(1, len(self.requests))
        self.assertEqual([], self.inserts)

    def test_invisible_palette_cancels_and_dispose_ignores_late_callback(self):
        self.press()
        self.move()
        self.dpg.invisible.add(self.binding.panel)
        self.release()
        self.assertEqual([], self.inserts)
        self.assertFalse(self.arbiter.palette_dragging)
        self.dpg.invisible.clear()
        self.press()
        self.move()
        registry = self.binding.metadata["drag_registry"]
        self.palette.dispose()
        self.dpg.clicks[-1]()
        self.release()
        self.assertFalse(self.dpg.does_item_exist(registry))
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertEqual([], self.inserts)

    def test_idle_motion_and_release_do_not_query_palette_visibility(self):
        self.dpg.missing_visibility.add(self.binding.panel)
        self.dpg.visibility_queries.clear()
        self.move()
        self.release()
        self.assertNotIn(self.binding.panel, self.dpg.visibility_queries)
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertEqual([], self.inserts)

    def test_missing_native_panel_visibility_allows_checked_drag(self):
        self.dpg.missing_visibility.add(self.binding.panel)
        self.press()
        self.assertIsNotNone(self.drag.token)
        self.move()
        self.release()
        self.assertEqual(1, len(self.inserts))
        self.assertEqual(1, self.workspace.session.undo_depth)
        self.assertFalse(self.arbiter.palette_dragging)

    def test_missing_mount_visibility_retains_clipping_and_explicit_hidden_rejection(self):
        self.dpg.missing_visibility.update((self.mount, self.leaf_item))
        self.assertEqual((160, 20, 200, 50), clipped_rect(self.dpg, self.leaf_item, self.mount))
        self.assertIsNone(self.selection.drop_target(self.preview, 205, 30))
        self.dpg.hidden.add(self.mount)
        self.assertIsNone(clipped_rect(self.dpg, self.leaf_item, self.mount))
        self.dpg.hidden.clear()
        self.dpg.missing_visibility.remove(self.leaf_item)
        self.dpg.invisible.add(self.leaf_item)
        self.assertIsNone(clipped_rect(self.dpg, self.leaf_item, self.mount))

    def test_missing_visibility_does_not_override_hidden_palette(self):
        self.dpg.missing_visibility.add(self.binding.panel)
        self.press()
        self.move()
        self.dpg.hidden.add(self.binding.panel)
        self.move()
        self.assertIsNone(self.drag.token)
        self.assertTrue(self.arbiter.palette_dragging)
        self.release()
        self.assertFalse(self.arbiter.palette_dragging)
        self.assertEqual([], self.inserts)

    def test_closed_palette_does_not_start(self):
        self.host.update(self.binding, replace(self.palette.state, closed=True))
        self.handle = next(iter(self.binding.metadata["drag_items"]))
        self.dpg.rects[self.handle] = ((5, 5), (48, 25))
        self.press()
        self.assertIsNone(self.drag.token)
        self.assertFalse(self.arbiter.palette_dragging)


if __name__ == "__main__":
    unittest.main()
