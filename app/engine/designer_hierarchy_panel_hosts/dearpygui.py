"""Dear PyGui host for the renderer-neutral designer hierarchy panel."""

from __future__ import annotations

from app.engine.designer_dpg_selection_intent import dispatch_selection, selection_mode
from app.framework.designer_hierarchy import DesignerHierarchyRow
from app.framework.designer_hierarchy_panel import DesignerHierarchyPanelBinding


class DearPyGuiDesignerHierarchyPanelHost:
    """Render visible hierarchy rows as disposable Dear PyGui presentation items."""

    def __init__(self, *, height: int = 260, diagnostics=None):
        self.height = max(80, int(height))
        if diagnostics is not None and not callable(diagnostics):
            raise TypeError("hierarchy drag diagnostics must be callable")
        self._diagnostics = diagnostics

    def _trace(self, event: str, **fields):
        if self._diagnostics is not None:
            self._diagnostics("hierarchy." + event, **fields)

    @staticmethod
    def _dpg():
        import dearpygui.dearpygui as dpg

        return dpg

    def _populate(
        self,
        binding: DesignerHierarchyPanelBinding,
        rows: tuple[DesignerHierarchyRow, ...],
    ) -> None:
        dpg = self._dpg()
        metadata = binding.metadata if isinstance(binding.metadata, dict) else {}
        body = metadata.get("body")
        if body is None or not dpg.does_item_exist(body):
            raise RuntimeError("Dear PyGui hierarchy panel body is unavailable")
        dpg.delete_item(body, children_only=True)
        binding.rows.clear()
        toggles: dict[str, object] = {}
        drop_targets: dict[object, tuple[str, str]] = {}
        on_select = metadata["on_select"]
        on_toggle = metadata["on_toggle"]
        on_reparent = metadata["on_reparent"]
        metadata["rows"] = rows
        generation = metadata.get("generation", 0) + 1
        metadata["generation"] = generation
        metadata["press"] = None
        group_selected = sum(row.selection_member for row in rows) > 1
        guard = metadata.get("can_start_drag", lambda: not group_selected)
        self._trace("rebuild", generation=generation, rows=len(rows),
                    members=sum(row.selection_member for row in rows))

        def current():
            return self.exists(binding) and metadata.get("generation") == generation

        def selected(sender, _app_data, node_id):
            if not current() or binding.rows.get(node_id) != sender:
                return
            press = metadata.pop("press", None)
            mode = press[1] if press and press[0] == node_id else selection_mode(dpg)
            self._trace("select", node=node_id, mode=mode, press=press,
                        generation=generation)
            dispatch_selection(on_select, node_id, mode)

        def drop(sender, source_id, _user_data=None):
            if not current() or not dpg.does_item_exist(sender):
                self._trace("drop_rejected", reason="stale_or_missing_sender",
                            sender=sender, source=source_id, generation=generation)
                return
            press = metadata.pop("press", None)
            target = drop_targets.get(sender)
            if target is None:
                self._trace("drop_rejected", reason="unregistered_sender",
                            sender=sender, source=source_id, press=press)
                return
            if press != (source_id, "replace", True):
                self._trace("drop_rejected", reason="press_mismatch",
                            source=source_id, target=target, press=press)
                return
            if not guard():
                self._trace("drop_rejected", reason="selection_group",
                            source=source_id, target=target)
                return
            # Native drop callbacks may omit user_data. The current sender
            # owns the destination; the payload supplies only the source ID.
            target_id, position = target
            self._trace("drop_dispatch", source=source_id, target=target_id,
                        position=position, generation=generation)
            if position == "into":
                result = on_reparent(source_id, target_id)
            else:
                result = on_reparent(source_id, target_id, position)
            self._trace("drop_result", source=source_id, target=target_id,
                        position=position, result=result)

        for row in rows:
            with dpg.group(parent=body, horizontal=True):
                if row.depth:
                    dpg.add_spacer(width=row.depth * 16)
                if row.expandable:
                    toggle = dpg.add_button(
                        label="-" if row.expanded else "+",
                        width=24,
                        user_data=row.node_id,
                        callback=lambda _s, _a, node_id: on_toggle(node_id),
                    )
                    toggles[row.node_id] = toggle
                else:
                    dpg.add_spacer(width=28)

                # Compact explicit insertion targets; the row itself retains
                # the original append-as-child gesture.
                if row.parent_id:
                    for position, caption in (("before", "Before"), ("after", "After")):
                        target_item = dpg.add_button(
                            label=caption, width=48,
                            user_data=(row.node_id, position),
                            payload_type="salix_designer_hierarchy_node",
                            drop_callback=drop,
                        )
                        drop_targets[target_item] = (row.node_id, position)
                label = f"{row.type_key}  [{row.node_id}]"
                if row.selected:
                    label += "  [Primary]"
                elif row.secondary_selected:
                    label += "  [Selected]"
                if row.focused:
                    label += "  *"
                item = dpg.add_selectable(
                    label=label,
                    default_value=bool(row.selection_member),
                    user_data=row.node_id,
                    callback=selected,
                    payload_type="salix_designer_hierarchy_node",
                    drop_callback=drop,
                )
                drop_targets[item] = (row.node_id, "into")
                binding.rows[row.node_id] = item
                if row.parent_id and guard():
                    # Native DPG drag payloads carry only the stable node ID.
                    # Reparent/slot/history policy remains in the framework
                    # presenter and immutable snapshot model.
                    with dpg.drag_payload(
                        parent=item,
                        drag_data=row.node_id,
                        payload_type="salix_designer_hierarchy_node",
                    ):
                        dpg.add_text(f"Move {row.type_key}")

        metadata["toggles"] = toggles

    def build(
        self,
        rows: tuple[DesignerHierarchyRow, ...],
        *,
        parent: object,
        title: str = "",
        on_select,
        on_toggle,
        on_reparent,
    ) -> DesignerHierarchyPanelBinding:
        dpg = self._dpg()
        panel = dpg.add_child_window(parent=parent, border=True, height=self.height)
        title_item = None
        if title:
            title_item = dpg.add_text(str(title), parent=panel)
            dpg.add_separator(parent=panel)
        body = dpg.add_group(parent=panel)
        binding = DesignerHierarchyPanelBinding(
            panel=panel,
            rows={},
            title_item=title_item,
            metadata={
                "body": body,
                "on_select": on_select,
                "on_toggle": on_toggle,
                "on_reparent": on_reparent,
                "toggles": {},
            },
        )
        registry = dpg.add_handler_registry()
        binding.metadata["press_registry"] = registry

        def record_press(*_):
            if not self.exists(binding):
                return
            metadata = binding.metadata
            metadata["press"] = None
            for node_id, item in binding.rows.items():
                if dpg.does_item_exist(item) and dpg.is_item_hovered(item):
                    mode = selection_mode(dpg)
                    allowed = metadata.get("can_start_drag", lambda: True)()
                    metadata["press"] = (node_id, mode, bool(allowed))
                    break
            self._trace("mouse_press", press=metadata["press"],
                        generation=metadata.get("generation"))

        dpg.add_mouse_click_handler(button=dpg.mvMouseButton_Left, callback=record_press,
                                    parent=registry)
        self._populate(binding, rows)
        return binding

    def set_drag_guard(self, binding, guard):
        binding.metadata["can_start_drag"] = guard
        self._populate(binding, binding.metadata["rows"])

    def update(
        self,
        binding: DesignerHierarchyPanelBinding,
        rows: tuple[DesignerHierarchyRow, ...],
    ) -> None:
        self._populate(binding, rows)

    def exists(self, binding: DesignerHierarchyPanelBinding) -> bool:
        try:
            return bool(self._dpg().does_item_exist(binding.panel))
        except Exception:
            return False

    def dispose(self, binding: DesignerHierarchyPanelBinding) -> None:
        dpg = self._dpg()
        registry = binding.metadata.get("press_registry")
        if registry is not None and dpg.does_item_exist(registry):
            dpg.delete_item(registry)
        if dpg.does_item_exist(binding.panel):
            dpg.delete_item(binding.panel)
        binding.rows.clear()
        if isinstance(binding.metadata, dict):
            binding.metadata.clear()
        binding.title_item = None
