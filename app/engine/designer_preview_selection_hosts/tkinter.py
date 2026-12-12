"""Tkinter host for clickable designer preview selection and highlighting."""

from __future__ import annotations

from collections.abc import Callable

from app.framework.designer_preview_selection import (
    DesignerPreviewSelectionBinding,
    DesignerPreviewSelectionTarget,
)


class TkinterDesignerPreviewSelectionHost:
    """Bind clicks to rendered Tk widgets and outline the selected mount frame."""

    def __init__(self, renderer):
        if renderer is None or not callable(getattr(renderer, "native_widget", None)):
            raise TypeError(
                "Tkinter designer preview-selection host requires a Tkinter renderer"
            )
        self._renderer = renderer

    def _target_item(self, target: DesignerPreviewSelectionTarget):
        try:
            return target.component.require_item()
        except RuntimeError:
            return None

    def _widgets(self, item: object) -> tuple[object, ...]:
        if item is None:
            return ()
        widget = self._renderer.native_widget(item)
        mount = getattr(item, "mount", None)
        result = []
        for candidate in (widget, mount):
            if candidate is not None and candidate not in result:
                result.append(candidate)
        return tuple(result)

    @staticmethod
    def _widget_exists(widget: object) -> bool:
        try:
            return bool(int(widget.winfo_exists()))
        except Exception:
            return False

    def _clear_bindings(self, metadata: dict) -> None:
        for widget, bind_id in metadata.get("click_bindings", ()):
            try:
                if bind_id and self._widget_exists(widget):
                    widget.unbind("<Button-1>", bind_id)
            except Exception:
                pass
        metadata["click_bindings"] = []

    def _clear_highlight(self, metadata: dict) -> None:
        for widget, thickness, background, colour in metadata.get("highlights", ()):
            try:
                if self._widget_exists(widget):
                    widget.configure(
                        highlightthickness=thickness,
                        highlightbackground=background,
                        highlightcolor=colour,
                    )
            except Exception:
                pass
        metadata["highlights"] = []

    def drop_target(self, binding, x, y):
        """Exact deepest native widget/mount hit, including its native children."""
        if not self.exists(binding):
            return None
        surface = self._renderer.native_widget(binding.surface)
        try:
            widget = surface.winfo_containing(x, y)
        except Exception:
            return None
        by_widget = {widget: node_id for node_id, item in binding.targets.items()
                     for widget in self._widgets(item)}
        while widget is not None:
            if widget in by_widget:
                return by_widget[widget]
            if widget is surface:
                break
            widget = getattr(widget, "master", None)
        return None

    def highlight_drop(self, binding, node_id):
        """Disposable outline strips do not alter native layout or selection."""
        metadata = binding.metadata
        if not isinstance(metadata, dict):
            return
        for strip in metadata.pop("drop_strips", ()):
            if self._widget_exists(strip):
                strip.destroy()
        if node_id is None:
            return
        item = binding.targets.get(node_id)
        mount = getattr(item, "mount", None)
        if mount is None or not self._widget_exists(mount):
            return
        from tkinter import Frame
        strips = []
        metadata["drop_strips"] = strips
        for geometry in (dict(relwidth=1, height=2), dict(relwidth=1, height=2, rely=1, anchor="sw"),
                         dict(relheight=1, width=2), dict(relheight=1, width=2, relx=1, anchor="ne")):
            strip = Frame(mount, background="#249c50", takefocus=False)
            strips.append(strip)
            strip.place(**geometry)
            strip.lift()

    def _bind_targets(
        self,
        binding: DesignerPreviewSelectionBinding,
        targets: tuple[DesignerPreviewSelectionTarget, ...],
    ) -> None:
        metadata = binding.metadata
        assert isinstance(metadata, dict)
        self.highlight_drop(binding, None)
        self._clear_bindings(metadata)
        self._clear_highlight(metadata)
        binding.targets.clear()
        on_select = metadata["on_select"]

        selected_items = []
        for target in targets:
            item = self._target_item(target)
            binding.targets[target.node_id] = item
            if target.selection_member:
                selected_items.append((item, target.selected))
            for widget in self._widgets(item):
                if not self._widget_exists(widget):
                    continue

                def clicked(event=None, node_id=target.node_id):
                    state = getattr(event, "state", 0)
                    mode = "toggle" if state & 0x4 else "add" if state & 0x1 else "replace"
                    if mode == "replace":
                        return on_select(node_id)
                    on_select(node_id, mode=mode)
                    return "break"

                try:
                    bind_id = widget.bind("<Button-1>", clicked, add="+")
                except Exception:
                    continue
                metadata["click_bindings"].append((widget, bind_id))

        for selected_item, primary in selected_items:
            mount = getattr(selected_item, "mount", None)
            if mount is None:
                mount = self._renderer.native_widget(selected_item)
            if not self._widget_exists(mount):
                continue
            try:
                old = (
                    mount,
                    mount.cget("highlightthickness"),
                    mount.cget("highlightbackground"),
                    mount.cget("highlightcolor"),
                )
                colour = "#2f8ed8" if primary else "#7396bd"
                mount.configure(
                    highlightthickness=2,
                    highlightbackground=colour,
                    highlightcolor=colour,
                )
                metadata["highlights"].append(old)
            except Exception:
                continue

    def build(
        self,
        targets: tuple[DesignerPreviewSelectionTarget, ...],
        *,
        parent: object,
        on_select: Callable[[str], object],
    ) -> DesignerPreviewSelectionBinding:
        if not callable(on_select):
            raise TypeError("designer preview-selection on_select callback must be callable")
        metadata = {
            "on_select": on_select,
            "click_bindings": [],
            "highlights": [],
        }
        binding = DesignerPreviewSelectionBinding(parent, {}, metadata)
        self._bind_targets(binding, targets)
        return binding

    def update(
        self,
        binding: DesignerPreviewSelectionBinding,
        targets: tuple[DesignerPreviewSelectionTarget, ...],
    ) -> None:
        if not self.exists(binding):
            raise RuntimeError("Tkinter designer preview-selection binding is stale")
        self._bind_targets(binding, targets)

    def exists(self, binding: DesignerPreviewSelectionBinding) -> bool:
        if not isinstance(binding, DesignerPreviewSelectionBinding):
            return False
        try:
            if self._renderer.exists(binding.surface):
                return True
        except Exception:
            pass
        widget = self._renderer.native_widget(binding.surface)
        return self._widget_exists(widget)

    def dispose(self, binding: DesignerPreviewSelectionBinding) -> None:
        if not isinstance(binding, DesignerPreviewSelectionBinding):
            return
        metadata = binding.metadata
        if isinstance(metadata, dict):
            self.highlight_drop(binding, None)
            self._clear_bindings(metadata)
            self._clear_highlight(metadata)
            metadata.clear()
        binding.targets.clear()
