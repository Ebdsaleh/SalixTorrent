"""Dear PyGui host for clickable designer preview selection and highlighting."""

from __future__ import annotations

from collections.abc import Callable

from app.engine.designer_dpg_drop_geometry import clipped_rect, contains
from app.engine.designer_dpg_selection_intent import dispatch_selection, selection_mode
from app.engine.designer_preview_pointer_arbiter import DearPyGuiDesignerPreviewPointerArbiter
from app.framework.designer_preview_selection import (
    DesignerPreviewSelectionBinding,
    DesignerPreviewSelectionTarget,
)


class DearPyGuiDesignerPreviewSelectionHost:
    """Bind one global pointer-down handler to current rendered preview items.

    Hit-testing is deliberately adapter-owned.  When several nested preview
    items report hover state, the deepest semantic target wins.  The visual
    selection indication is a transient viewport draw rectangle and never
    becomes part of the designer document or preview component tree.
    """

    def __init__(self, *, pointer_arbiter: DearPyGuiDesignerPreviewPointerArbiter | None = None):
        self.pointer_arbiter = pointer_arbiter

    @staticmethod
    def _dpg():
        import dearpygui.dearpygui as dpg

        return dpg

    @staticmethod
    def _mouse_position(dpg):
        try:
            position = dpg.get_mouse_pos(local=False)
        except TypeError:
            position = dpg.get_mouse_pos()
        return float(position[0]), float(position[1])

    @staticmethod
    def _target_item(target: DesignerPreviewSelectionTarget):
        try:
            return target.component.require_item()
        except RuntimeError:
            return None

    def _ordered_targets(self, targets):
        resolved = []
        for target in targets:
            item = self._target_item(target)
            resolved.append((target.depth, target.node_id, item, target.selected, target.selection_member))
        resolved.sort(key=lambda value: value[0], reverse=True)
        return resolved

    def refresh_highlights(self, binding: DesignerPreviewSelectionBinding) -> None:
        """Refresh only changed clipped outlines; drop feedback has its own owner."""
        if not self.exists(binding):
            return
        dpg = self._dpg()
        metadata = binding.metadata
        draws = metadata["selection_draws"]
        wanted = {}
        for _depth, node_id, item, primary, member in metadata["ordered"]:
            if member:
                bounds = clipped_rect(dpg, item, binding.surface)
                if bounds is not None:
                    wanted[node_id] = (bounds, primary)
        for node_id, (draw, bounds, primary) in tuple(draws.items()):
            if wanted.get(node_id) != (bounds, primary) or not dpg.does_item_exist(draw):
                if dpg.does_item_exist(draw):
                    dpg.delete_item(draw)
                draws.pop(node_id)
        for node_id, (bounds, primary) in wanted.items():
            if node_id not in draws:
                colour = (72, 178, 255, 255) if primary else (115, 150, 189, 255)
                draw = dpg.draw_rectangle(bounds[:2], bounds[2:], color=colour,
                                          thickness=2.0, parent=metadata["drawlist"])
                draws[node_id] = (draw, bounds, primary)

    def build(
        self,
        targets: tuple[DesignerPreviewSelectionTarget, ...],
        *,
        parent: object,
        on_select: Callable[[str], object],
    ) -> DesignerPreviewSelectionBinding:
        if not callable(on_select):
            raise TypeError("designer preview-selection on_select callback must be callable")
        dpg = self._dpg()
        ordered = self._ordered_targets(targets)
        by_id = {node_id: item for _depth, node_id, item, _selected, _member in ordered}
        # Preserve semantic preorder in the externally visible binding map.
        mapping = {target.node_id: by_id.get(target.node_id) for target in targets}

        handler_registry = dpg.add_handler_registry()
        drawlist = dpg.add_viewport_drawlist(front=True)
        metadata = {
            "handler_registry": handler_registry,
            "drawlist": drawlist,
            "selection_draws": {},
            "press_seen": False,
            "drop_draw": None,
            "ordered": ordered,
            "on_select": on_select,
        }
        binding = DesignerPreviewSelectionBinding(parent, mapping, metadata)

        def pressed(_sender=None, _app_data=None, _user_data=None):
            if not self.exists(binding) or metadata.get("press_seen"):
                return
            # A held-button event is not a second click. Latch even when the
            # initial press belongs to another surface or direct manipulation.
            metadata["press_seen"] = True
            x, y = self._mouse_position(dpg)
            if self.pointer_arbiter is not None and self.pointer_arbiter.blocks_selection(x, y):
                return
            for _depth, node_id, item, _primary, _member in tuple(metadata.get("ordered", ())):
                if item is not None and dpg.does_item_exist(item) and dpg.is_item_hovered(item):
                    if self.pointer_arbiter is not None:
                        self.pointer_arbiter.begin_selection_press()
                    dispatch_selection(on_select, node_id, selection_mode(dpg))
                    return

        def released(*_):
            if self.exists(binding):
                metadata["press_seen"] = False
                if self.pointer_arbiter is not None:
                    self.pointer_arbiter.end_selection_press()

        dpg.add_mouse_down_handler(
            button=dpg.mvMouseButton_Left,
            callback=pressed,
            parent=handler_registry,
        )
        dpg.add_mouse_release_handler(button=dpg.mvMouseButton_Left, callback=released,
                                      parent=handler_registry)
        self.refresh_highlights(binding)
        return binding

    def update(
        self,
        binding: DesignerPreviewSelectionBinding,
        targets: tuple[DesignerPreviewSelectionTarget, ...],
    ) -> None:
        if not self.exists(binding):
            raise RuntimeError("Dear PyGui designer preview-selection binding is stale")
        self.highlight_drop(binding, None)
        ordered = self._ordered_targets(targets)
        binding.targets.clear()
        by_id = {node_id: item for _depth, node_id, item, _selected, _member in ordered}
        for target in targets:
            binding.targets[target.node_id] = by_id.get(target.node_id)
        assert isinstance(binding.metadata, dict)
        binding.metadata["ordered"] = ordered
        self.refresh_highlights(binding)

    def _palette_capture_point(self, x, y):
        """Geometric fallback only while the shared arbiter owns a palette drag."""
        if self.pointer_arbiter is not None and self.pointer_arbiter.palette_dragging:
            return float(x), float(y)
        return None

    def drop_target(self, binding, x, y):
        if not self.exists(binding):
            return None
        dpg = self._dpg()
        capture = self._palette_capture_point(x, y)
        for _depth, node_id, item, _selected, _member in binding.metadata["ordered"]:
            if item is None or not dpg.does_item_exist(item):
                continue
            bounds = clipped_rect(dpg, item, binding.surface,
                                  native_hover=dpg.is_item_hovered(item),
                                  captured_pointer=capture)
            if contains(bounds, x, y):
                return node_id
        return None

    def highlight_drop(self, binding, node_id):
        if binding is None or not isinstance(binding.metadata, dict):
            return
        dpg = self._dpg()
        metadata = binding.metadata
        old = metadata.pop("drop_draw", None)
        if old is not None and dpg.does_item_exist(old):
            dpg.delete_item(old)
        if node_id is None or not self.exists(binding):
            return
        item = binding.targets.get(node_id)
        capture = None
        if self.pointer_arbiter is not None and self.pointer_arbiter.palette_dragging:
            capture = self._palette_capture_point(*self._mouse_position(dpg))
        bounds = (clipped_rect(dpg, item, binding.surface,
                               native_hover=dpg.is_item_hovered(item),
                               captured_pointer=capture)
                  if item is not None and dpg.does_item_exist(item) else None)
        if bounds is not None:
            metadata["drop_draw"] = dpg.draw_rectangle(
                bounds[:2], bounds[2:], color=(65, 210, 105, 255), thickness=2.0,
                parent=metadata["drawlist"],
            )

    def exists(self, binding: DesignerPreviewSelectionBinding) -> bool:
        if not isinstance(binding, DesignerPreviewSelectionBinding):
            return False
        dpg = self._dpg()
        metadata = binding.metadata
        if not isinstance(metadata, dict):
            return False
        try:
            return bool(
                dpg.does_item_exist(metadata.get("handler_registry"))
                and dpg.does_item_exist(metadata.get("drawlist"))
            )
        except Exception:
            return False

    def dispose(self, binding: DesignerPreviewSelectionBinding) -> None:
        if not isinstance(binding, DesignerPreviewSelectionBinding):
            return
        dpg = self._dpg()
        metadata = binding.metadata
        if not isinstance(metadata, dict):
            return
        if self.pointer_arbiter is not None:
            self.pointer_arbiter.end_selection_press()
        for draw, _bounds, _primary in metadata.get("selection_draws", {}).values():
            if dpg.does_item_exist(draw):
                dpg.delete_item(draw)
        for key in ("drop_draw", "handler_registry", "drawlist"):
            item = metadata.get(key)
            if item is None:
                continue
            try:
                if dpg.does_item_exist(item):
                    dpg.delete_item(item)
            except Exception:
                pass
        metadata.clear()
        binding.targets.clear()
