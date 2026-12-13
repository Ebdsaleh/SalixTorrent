"""Align fixed positioned siblings in document-local logical coordinates.

The primary (last selected ID) is the reference.  This command never reads
native geometry or changes selection, layout dimensions, margins or order.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from .components.placement import Placement, placement_from_descriptor
from .designer import DesignerSnapshot
from .designer_structure import ReparentDesignerNode, locate_designer_node


DesignerAlignment = Literal["left", "horizontal_center", "right", "top", "vertical_center", "bottom"]
_ALIGNMENT_LABELS = {
    "left": "Align left",
    "horizontal_center": "Align horizontal centres",
    "right": "Align right",
    "top": "Align top",
    "vertical_center": "Align vertical centres",
    "bottom": "Align bottom",
}


DESIGNER_ALIGNMENT_MODES = tuple(_ALIGNMENT_LABELS)


def alignment_label(alignment: DesignerAlignment) -> str:
    """Return the shared command/history label for one alignment mode."""

    if not isinstance(alignment, str) or alignment not in _ALIGNMENT_LABELS:
        raise ValueError("unknown designer alignment")
    return _ALIGNMENT_LABELS[alignment]


@dataclass(frozen=True)
class AlignDesignerNodes:
    """One atomic edit of fixed child relationships under a common panel.

    Edge/centre operations use explicit logical dimensions, never rendered
    measurements or inherited defaults. Centres are rounded down to an integer
    coordinate when the difference in dimensions is odd (at most half a pixel).
    Negative origins are rejected rather than clamped or silently moving the
    reference. All targets are checked before any candidate edit is applied.
    """

    node_ids: tuple[str, ...]
    alignment: DesignerAlignment

    def __init__(self, node_ids: Iterable[str], alignment: DesignerAlignment):
        alignment_label(alignment)
        if isinstance(node_ids, (str, bytes)):
            raise TypeError("alignment requires an iterable of stable IDs")
        ids = tuple(node_ids)
        if (len(ids) < 2 or any(not isinstance(n, str) or not n or n.strip() != n for n in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("alignment requires at least two distinct stable IDs")
        object.__setattr__(self, "node_ids", ids)
        object.__setattr__(self, "alignment", alignment)

    @property
    def label(self) -> str:
        return alignment_label(self.alignment)

    def apply(self, snapshot: DesignerSnapshot) -> DesignerSnapshot:
        locations = tuple(locate_designer_node(snapshot, key) for key in self.node_ids)
        parent_id = locations[-1].parent_id
        if not parent_id or any(loc.parent_id != parent_id or loc.parent_type_key != "container.positioned"
                                or loc.slot != "children" or loc.index is None for loc in locations):
            raise ValueError("alignment requires siblings in one positioned panel")
        nodes = {node.node_id: node for node in snapshot.root.walk()}
        horizontal = self.alignment in ("left", "horizontal_center", "right")
        axis = "x" if horizontal else "y"
        dimension = "layout.width" if horizontal else "layout.height"
        leading = self.alignment in ("left", "top")
        centre = self.alignment in ("horizontal_center", "vertical_center")
        positions = []
        for loc in locations:
            metadata = loc.metadata or {}
            raw = metadata.get("placement")
            if not isinstance(raw, Mapping) or raw.get("kind") != "fixed":
                raise ValueError("alignment requires fixed placement, not anchors")
            # Refuse ambiguous descriptors; do not normalise existing data or
            # drop unknown relationship semantics as a side effect of alignment.
            placement = placement_from_descriptor(raw)
            if not isinstance(placement, Placement) or dict(raw) != placement.to_descriptor():
                raise ValueError("alignment requires canonical fixed placement metadata")
            margins = raw.get("margin")
            if (any(type(raw.get(k)) is not int for k in ("x", "y"))
                    or not isinstance(margins, list) or len(margins) != 4
                    or any(type(value) is not int for value in margins)
                    or type(raw.get("affects_layout")) is not bool):
                raise ValueError("alignment requires canonical integer placement and margins")
            margin = placement.margin.left if horizontal else placement.margin.top
            start = placement.local_x if horizontal else placement.local_y
            size = 0
            if not leading:
                size = nodes[loc.node_id].properties.get(dimension)
                if type(size) is not int or size <= 0:
                    raise ValueError(f"alignment requires explicit positive {dimension}")
            positions.append((loc, raw, margin, start, size))

        _, _, _, ref_start, ref_size = positions[-1]
        edits = []
        for loc, raw, margin, start, size in positions[:-1]:
            if leading:
                aligned_start = ref_start
            elif centre:
                aligned_start = ref_start + (ref_size - size) // 2
            else:
                aligned_start = ref_start + ref_size - size
            origin = aligned_start - margin
            if origin < 0:
                raise ValueError("alignment would require negative placement")
            if aligned_start != start:
                metadata = dict(loc.metadata or {})
                metadata["placement"] = {**raw, axis: origin}
                edits.append(ReparentDesignerNode(loc.node_id, parent_id, index=loc.index,
                                                  slot=loc.slot, metadata=metadata))

        # Existing checked structural commands validate slot/relationship data.
        # Reinsert at the identical index, so order and identity are unchanged.
        candidate = snapshot
        for edit in edits:
            candidate = edit.apply(candidate)
        return candidate
