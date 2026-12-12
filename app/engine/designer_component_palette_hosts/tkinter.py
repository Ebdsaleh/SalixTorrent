"""Tkinter host for the renderer-neutral designer component palette."""

from __future__ import annotations

from itertools import count

from app.engine.component_renderers.tkinter import TkinterRenderer
from app.framework.designer_component_palette import (
    DesignerComponentPaletteBinding,
    DesignerComponentPaletteState,
)


class TkinterDesignerComponentPaletteHost:
    """Render grouped palette entries through ttk.Treeview without owning policy."""

    def __init__(self, renderer: TkinterRenderer, *, height_rows: int = 8):
        if not isinstance(renderer, TkinterRenderer):
            raise TypeError("TkinterDesignerComponentPaletteHost requires a TkinterRenderer")
        self.renderer = renderer
        self.height_rows = max(5, int(height_rows))
        self._ids = count(1)
        self._drag = None

    @staticmethod
    def _exists_widget(widget) -> bool:
        try:
            return bool(int(widget.winfo_exists()))
        except Exception:
            return False

    @staticmethod
    def _category_label(category: str) -> str:
        return str(category).replace("_", " ").strip().title()

    def _populate(
        self,
        binding: DesignerComponentPaletteBinding,
        state: DesignerComponentPaletteState,
    ) -> None:
        metadata = binding.metadata if isinstance(binding.metadata, dict) else {}
        tree = metadata.get("tree")
        if tree is None or not self._exists_widget(tree):
            raise RuntimeError("Tkinter component palette tree is unavailable")

        drag = metadata.get("drag")
        if drag is not None:
            drag.cancel()
        existing = tree.get_children("")
        if existing:
            tree.delete(*existing)
        binding.items.clear()
        reverse: dict[str, str] = {}

        by_category = {category: [] for category in state.categories}
        for entry in state.entries:
            by_category.setdefault(entry.category, []).append(entry)

        for category in state.categories:
            category_iid = f"ecosystem_designer_palette_category_{next(self._ids)}"
            tree.insert(
                "",
                "end",
                iid=category_iid,
                text=self._category_label(category),
                open=True,
            )
            for entry in by_category.get(category, ()):
                iid = f"ecosystem_designer_palette_item_{next(self._ids)}"
                suffix = "  ▸" if entry.accepts_children else ""
                tree.insert(category_iid, "end", iid=iid, text=f"{entry.label}{suffix}",
                            values=("Drag",) if drag is not None else ())
                binding.items[entry.component_type_key] = iid
                reverse[iid] = entry.component_type_key

        metadata["reverse"] = reverse
        metadata["closed"] = state.closed

    def build(
        self,
        state: DesignerComponentPaletteState,
        *,
        parent: object,
        title: str = "",
        on_activate,
    ) -> DesignerComponentPaletteBinding:
        from tkinter import ttk

        parent_widget = self.renderer.content_widget(parent)
        if parent_widget is None:
            raise RuntimeError("Tkinter component palette parent has no widget")

        frame = ttk.LabelFrame(parent_widget, text=str(title or "Components"))
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, show="tree", selectmode="browse", height=self.height_rows)
        tree.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        scrollbar.pack(side="right", fill="y")
        tree.configure(yscrollcommand=scrollbar.set)

        binding = DesignerComponentPaletteBinding(
            panel=frame,
            items={},
            metadata={
                "tree": tree,
                "scrollbar": scrollbar,
                "reverse": {},
                "closed": state.closed,
                "on_activate": on_activate,
            },
        )

        def activate_current(_event=None):
            metadata = binding.metadata if isinstance(binding.metadata, dict) else {}
            if metadata.get("closed"):
                return None
            if _event is not None and getattr(_event, "num", None) == 1:
                if tree.identify_column(_event.x) != "#0":
                    return "break"
            selection = tuple(tree.selection())
            iid = str(selection[0]) if selection else str(tree.focus())
            component_key = str(metadata.get("reverse", {}).get(iid, ""))
            if component_key:
                return on_activate(component_key)
            return None

        binding.metadata["activate_current"] = activate_current
        tree.bind("<Double-1>", activate_current, add="+")
        tree.bind("<Return>", activate_current, add="+")
        self._populate(binding, state)
        if self._drag is not None:
            self.enable_drag(binding, self._drag)
        return binding

    def enable_drag(self, binding, drag):
        """Install a distinct drag column; label double-click/Return stay intact."""
        metadata = binding.metadata
        tree = metadata["tree"]
        self._drag = drag
        metadata["drag"] = drag
        tree.configure(columns=("drag",), displaycolumns=("drag",))
        tree.column("#0", width=150, stretch=True)
        tree.column("drag", width=48, minwidth=48, stretch=False, anchor="center")
        for iid in binding.items.values():
            tree.item(iid, values=("Drag",))

        def press(event):
            if metadata.get("closed") or tree.identify_column(event.x) != "#1":
                return None
            key = metadata["reverse"].get(tree.identify_row(event.y))
            if key:
                tree.focus_set()
                drag.press(key, event.x_root, event.y_root)
            return "break"

        def motion(event):
            if drag.token is not None:
                drag.motion(event.x_root, event.y_root)
                return "break"

        def release(event):
            if drag.token is not None:
                drag.release(event.x_root, event.y_root)
                return "break"

        def cancel(_event=None):
            if drag.token is not None:
                drag.cancel()
                return "break"

        def double_press(event):
            if tree.identify_column(event.x) == "#1":
                return press(event)
            return metadata["activate_current"](event)

        tree.bind("<ButtonPress-1>", press, add="+")
        tree.bind("<Double-1>", double_press)
        tree.bind("<B1-Motion>", motion, add="+")
        tree.bind("<ButtonRelease-1>", release, add="+")
        tree.bind("<Escape>", cancel, add="+")
        tree.bind("<FocusOut>", cancel, add="+")
        tree.bind("<Unmap>", cancel, add="+")

    def update(
        self,
        binding: DesignerComponentPaletteBinding,
        state: DesignerComponentPaletteState,
    ) -> None:
        self._populate(binding, state)

    def exists(self, binding: DesignerComponentPaletteBinding) -> bool:
        return self._exists_widget(binding.panel)

    def dispose(self, binding: DesignerComponentPaletteBinding) -> None:
        if isinstance(binding.metadata, dict) and binding.metadata.get("drag") is not None:
            binding.metadata["drag"].cancel()
        if self._exists_widget(binding.panel):
            try:
                binding.panel.destroy()
            except Exception:
                pass
        binding.items.clear()
        if isinstance(binding.metadata, dict):
            binding.metadata.clear()
        binding.title_item = None
