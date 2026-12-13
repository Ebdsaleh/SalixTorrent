"""Dear PyGui host for the renderer-neutral designer component palette."""

from __future__ import annotations

from app.engine.designer_dpg_drop_geometry import clipped_rect, contains, visible_or_shown
from app.framework.designer_component_palette import (
    DesignerComponentPaletteBinding,
    DesignerComponentPaletteState,
)


class DearPyGuiDesignerComponentPaletteHost:
    """Render catalog entries as grouped disposable Dear PyGui tool buttons."""

    def __init__(self, *, height: int = 190, pointer_arbiter=None):
        self.height = max(100, int(height))
        self.pointer_arbiter = pointer_arbiter
        self._drag = None
        self._drag_binding = None

    @staticmethod
    def _dpg():
        import dearpygui.dearpygui as dpg

        return dpg

    @staticmethod
    def _category_label(category: str) -> str:
        return str(category).replace("_", " ").strip().title()

    def _populate(
        self,
        binding: DesignerComponentPaletteBinding,
        state: DesignerComponentPaletteState,
    ) -> None:
        dpg = self._dpg()
        metadata = binding.metadata if isinstance(binding.metadata, dict) else {}
        body = metadata.get("body")
        if body is None or not dpg.does_item_exist(body):
            raise RuntimeError("Dear PyGui component palette body is unavailable")

        self._cancel_drag(binding)
        metadata["drag_items"] = {}
        metadata["state"] = state
        dpg.delete_item(body, children_only=True)
        binding.items.clear()
        on_activate = metadata["on_activate"]
        enabled = not state.closed

        by_category = {category: [] for category in state.categories}
        for entry in state.entries:
            by_category.setdefault(entry.category, []).append(entry)

        for category in state.categories:
            header = dpg.add_collapsing_header(
                label=self._category_label(category),
                default_open=True,
                parent=body,
            )
            for entry in by_category.get(category, ()):
                suffix = "  ▸" if entry.accepts_children else ""
                parent = header
                if metadata.get("drag") is not None:
                    parent = dpg.add_group(horizontal=True, parent=header)
                    handle = dpg.add_button(label="Drag", width=44, parent=parent, enabled=enabled)
                    metadata["drag_items"][handle] = entry.component_type_key
                item = dpg.add_button(
                    label=f"{entry.label}{suffix}",
                    parent=parent,
                    width=-1,
                    enabled=enabled,
                    user_data=entry.component_type_key,
                    callback=lambda _s, _a, component_key: on_activate(component_key),
                )
                binding.items[entry.component_type_key] = item

    def build(
        self,
        state: DesignerComponentPaletteState,
        *,
        parent: object,
        title: str = "",
        on_activate,
    ) -> DesignerComponentPaletteBinding:
        dpg = self._dpg()
        panel = dpg.add_child_window(parent=parent, border=True, height=self.height)
        title_item = None
        if title:
            title_item = dpg.add_text(str(title), parent=panel)
            dpg.add_separator(parent=panel)
        body = dpg.add_group(parent=panel)
        binding = DesignerComponentPaletteBinding(
            panel=panel,
            items={},
            title_item=title_item,
            metadata={"body": body, "on_activate": on_activate},
        )
        self._populate(binding, state)
        if self._drag is not None:
            if self._drag_binding is not None:
                self.dispose(self._drag_binding)
            self.enable_drag(binding, self._drag)
        return binding

    def _cancel_drag(self, binding, *, release_pointer=False):
        metadata = binding.metadata
        drag = metadata.get("drag")
        if drag is None:
            return
        try:
            drag.cancel()
        finally:
            if release_pointer and self.pointer_arbiter is not None and metadata.pop("owns_pointer", False):
                self.pointer_arbiter.end_palette_drag()

    def enable_drag(self, binding, drag):
        """Separate click buttons from drag handles; one global gesture registry."""
        dpg = self._dpg()
        metadata = binding.metadata
        if metadata.get("drag_registry") is not None:
            raise RuntimeError("palette drag already enabled")
        self._drag = drag
        self._drag_binding = binding
        metadata["drag"] = drag
        registry = dpg.add_handler_registry()
        metadata["drag_registry"] = registry
        self._populate(binding, metadata["state"])

        def position():
            x, y = dpg.get_mouse_pos(local=False)
            return float(x), float(y)

        def live():
            if metadata.get("drag") is not drag:
                return False
            if not self.exists(binding) or not visible_or_shown(dpg, binding.panel):
                self._cancel_drag(binding)
                return False
            return True

        def press(*_):
            if not live():
                return
            # A new click also retires an abandoned gesture (lost release).
            if drag.token is not None or metadata.get("owns_pointer"):
                self._cancel_drag(binding, release_pointer=True)
            if metadata["state"].closed:
                return
            x, y = position()
            for item, key in metadata["drag_items"].items():
                if not contains(clipped_rect(dpg, item, binding.panel), x, y):
                    continue
                if not dpg.is_item_hovered(item):
                    continue
                if self.pointer_arbiter is not None:
                    if not self.pointer_arbiter.begin_palette_drag():
                        return
                    metadata["owns_pointer"] = True
                try:
                    if not drag.press(key, x, y):
                        self._cancel_drag(binding, release_pointer=True)
                except Exception:
                    self._cancel_drag(binding, release_pointer=True)
                    raise
                return

        def motion(*_):
            if drag.token is None or not live():
                return
            try:
                drag.motion(*position())
            finally:
                if drag.token is None:
                    self._cancel_drag(binding)

        def release(*_):
            if metadata.get("drag") is not drag:
                return
            try:
                if drag.token is not None and live():
                    drag.release(*position())
            finally:
                self._cancel_drag(binding, release_pointer=True)

        def cancel(*_):
            # Selection/resize still observe held-button events. Keep ownership
            # until release even after cancelling the semantic drag.
            self._cancel_drag(binding)

        dpg.add_mouse_click_handler(button=dpg.mvMouseButton_Left, callback=press, parent=registry)
        dpg.add_mouse_move_handler(callback=motion, parent=registry)
        dpg.add_mouse_release_handler(button=dpg.mvMouseButton_Left, callback=release, parent=registry)
        dpg.add_key_press_handler(key=dpg.mvKey_Escape, callback=cancel, parent=registry)

    def update(
        self,
        binding: DesignerComponentPaletteBinding,
        state: DesignerComponentPaletteState,
    ) -> None:
        self._populate(binding, state)

    def exists(self, binding: DesignerComponentPaletteBinding) -> bool:
        try:
            return bool(self._dpg().does_item_exist(binding.panel))
        except Exception:
            return False

    def dispose(self, binding: DesignerComponentPaletteBinding) -> None:
        dpg = self._dpg()
        if self._drag_binding is binding:
            self._drag_binding = None
        if isinstance(binding.metadata, dict):
            self._cancel_drag(binding, release_pointer=True)
            registry = binding.metadata.get("drag_registry")
            if registry is not None and dpg.does_item_exist(registry):
                dpg.delete_item(registry)
        if dpg.does_item_exist(binding.panel):
            dpg.delete_item(binding.panel)
        binding.items.clear()
        if isinstance(binding.metadata, dict):
            binding.metadata.clear()
        binding.title_item = None
