"""Dear PyGui host for the renderer-neutral designer component palette."""

from __future__ import annotations

from app.engine.designer_dpg_drop_geometry import _rect, clipped_rect, contains, visible_or_shown
from app.framework.designer_component_palette import (
    DesignerComponentPaletteBinding,
    DesignerComponentPaletteState,
)


class DearPyGuiDesignerComponentPaletteHost:
    """Render catalog entries as grouped disposable Dear PyGui tool buttons."""

    def __init__(self, *, height: int = 190, pointer_arbiter=None,
                 diagnostics=None):
        self.height = max(100, int(height))
        self.pointer_arbiter = pointer_arbiter
        if diagnostics is not None and not callable(diagnostics):
            raise TypeError("palette drag diagnostics must be callable")
        self._diagnostics = diagnostics
        self._drag = None
        self._drag_binding = None

    def _trace(self, event: str, **fields):
        if self._diagnostics is not None:
            self._diagnostics("palette." + event, **fields)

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
        metadata["drag_labels"] = {}
        metadata["drag_rows"] = {}
        metadata.pop("idle_motion_logged", None)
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
                    metadata["drag_labels"][handle] = entry.label
                    metadata["drag_rows"][handle] = parent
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

    def _clear_drag_drawings(self, binding):
        """Remove only transient viewport drawings, never document items."""
        dpg = self._dpg()
        metadata = binding.metadata
        for key in ("feedback_source_draw", "feedback_cursor_draw",
                    "feedback_label_draw"):
            item = metadata.pop(key, None)
            if item is not None and dpg.does_item_exist(item):
                dpg.delete_item(item)

    def _draw_drag_feedback(self, binding, *, dragging=False,
                            x=None, y=None, valid=False):
        """Source border from press; floating pointer hint after threshold."""
        dpg = self._dpg()
        metadata = binding.metadata
        self._clear_drag_drawings(binding)
        drawlist = metadata.get("feedback_drawlist")
        bounds = metadata.get("feedback_source_bounds")
        if drawlist is None or not dpg.does_item_exist(drawlist) or bounds is None:
            return
        colour = ((55, 201, 121, 255) if valid else
                  (247, 177, 66, 255) if dragging else
                  (77, 158, 250, 255))
        try:
            metadata["feedback_source_draw"] = dpg.draw_rectangle(
                bounds[:2], bounds[2:], color=colour, thickness=2.5,
                parent=drawlist,
            )
            if dragging and x is not None and y is not None:
                metadata["feedback_cursor_draw"] = dpg.draw_rectangle(
                    (x + 12, y + 10), (x + 28, y + 26),
                    color=colour, thickness=2.0, parent=drawlist,
                )
                caption = str(metadata.get("feedback_source_label", "Component"))
                text = ("Drop " if valid else "Dragging ") + caption
                metadata["feedback_label_draw"] = dpg.draw_text(
                    (x + 32, y + 13), text, color=colour, size=13,
                    parent=drawlist,
                )
        except Exception as exc:
            # A disposable visual affordance is never a reason to abort a
            # valid pointer gesture or checked insertion transaction.
            self._trace("feedback_unavailable", error=repr(exc))
            self._clear_drag_drawings(binding)

    def _cancel_drag(self, binding, *, release_pointer=False):
        metadata = binding.metadata
        self._clear_drag_drawings(binding)
        for key in ("feedback_source_bounds", "feedback_source_label",
                    "feedback_phase"):
            metadata.pop(key, None)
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
        metadata["feedback_drawlist"] = dpg.add_viewport_drawlist(front=True)
        self._populate(binding, metadata["state"])

        def position():
            x, y = dpg.get_mouse_pos(local=False)
            return float(x), float(y)

        def live():
            if metadata.get("drag") is not drag:
                self._trace("inactive_binding")
                return False
            if not self.exists(binding) or not visible_or_shown(dpg, binding.panel):
                self._trace("invisible_panel", panel=binding.panel)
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
            samples = []
            for item, key in metadata["drag_items"].items():
                hovered = dpg.is_item_hovered(item)
                bounds = clipped_rect(dpg, item, binding.panel, native_hover=hovered)
                if self._diagnostics is not None:
                    samples.append((item, key, bounds))
                if not contains(bounds, x, y):
                    continue
                if not hovered:
                    self._trace("not_hovered", item=item, key=key, bounds=bounds,
                                x=x, y=y)
                    continue
                if self.pointer_arbiter is not None:
                    if not self.pointer_arbiter.begin_palette_drag():
                        self._trace("pointer_denied", item=item, key=key)
                        return
                    metadata["owns_pointer"] = True
                try:
                    accepted = drag.press(key, x, y)
                    self._trace("press", item=item, key=key, x=x, y=y,
                                accepted=accepted)
                    if not accepted:
                        self._cancel_drag(binding, release_pointer=True)
                    else:
                        row = metadata["drag_rows"].get(item)
                        row_bounds = _rect(dpg, row) if row is not None else None
                        # When the native row is measurable, outline the whole
                        # component entry, not just its small Drag handle.
                        metadata["feedback_source_bounds"] = (
                            row_bounds if contains(row_bounds, x, y) else bounds
                        )
                        metadata["feedback_source_label"] = metadata["drag_labels"].get(item, key)
                        metadata["feedback_phase"] = "pressed"
                        self._draw_drag_feedback(binding)
                        self._trace("feedback", phase="pressed",
                                    key=key, source=item)
                except Exception:
                    self._cancel_drag(binding, release_pointer=True)
                    raise
                return
            self._trace("unmatched_press", x=x, y=y, handles=samples)
            if (self._diagnostics is not None and samples
                    and not metadata.get("geometry_chain_logged")
                    and all(bounds is None for _item, _key, bounds in samples)):
                # Report one actual ancestor chain if native clipping is still
                # unexpectedly empty; never spam each subsequent mouse press.
                metadata["geometry_chain_logged"] = True
                chain = []
                seen = set()
                current = samples[0][0]
                while current is not None and current not in seen and len(chain) < 16:
                    seen.add(current)
                    try:
                        info = dpg.get_item_info(current)
                        lo = dpg.get_item_rect_min(current)
                        hi = dpg.get_item_rect_max(current)
                        shown = dpg.is_item_shown(current)
                        chain.append((current, info.get("type"), lo, hi, shown))
                        if current == binding.panel:
                            break
                        current = dpg.get_item_parent(current)
                    except (AttributeError, TypeError, ValueError,
                            RuntimeError, SystemError, KeyError) as exc:
                        chain.append((current, "error", repr(exc)))
                        break
                self._trace("geometry_chain", items=chain)

        def motion(*_):
            if drag.token is None:
                if (self._diagnostics is not None
                        and not metadata.get("idle_motion_logged")):
                    metadata["idle_motion_logged"] = True
                    self._trace("idle_motion")
                return
            if not live():
                return
            try:
                x, y = position()
                feedback = drag.motion(x, y)
                if drag.token is not None and feedback is not None:
                    dragging = feedback.disposition == "drag"
                    valid = dragging and feedback.target_id is not None
                    phase = "valid" if valid else "dragging" if dragging else "pressed"
                    self._draw_drag_feedback(binding, dragging=dragging,
                                             x=x, y=y, valid=valid)
                    if metadata.get("feedback_phase") != phase:
                        metadata["feedback_phase"] = phase
                        self._trace("feedback", phase=phase,
                                    target=feedback.target_id)
            finally:
                if drag.token is None:
                    self._cancel_drag(binding)

        def release(*_):
            if metadata.get("drag") is not drag:
                return
            self._trace("mouse_release", token=drag.token,
                        owns_pointer=metadata.get("owns_pointer", False))
            try:
                if drag.token is not None and live():
                    drag.release(*position())
            finally:
                self._cancel_drag(binding, release_pointer=True)

        def cancel(*_):
            self._trace("escape", token=drag.token)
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
            for key in ("drag_registry", "feedback_drawlist"):
                item = binding.metadata.get(key)
                if item is not None and dpg.does_item_exist(item):
                    dpg.delete_item(item)
        if dpg.does_item_exist(binding.panel):
            dpg.delete_item(binding.panel)
        binding.items.clear()
        if isinstance(binding.metadata, dict):
            binding.metadata.clear()
        binding.title_item = None
