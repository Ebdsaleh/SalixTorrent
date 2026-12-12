"""Viewport-space, clipped Dear PyGui hit testing for palette drag only."""
from math import isfinite


def _rect(dpg, item):
    try:
        lo, hi = dpg.get_item_rect_min(item), dpg.get_item_rect_max(item)
        bounds = tuple(float(v) for v in (*lo, *hi))
        if len(bounds) == 4 and all(map(isfinite, bounds)) and bounds[0] < bounds[2] and bounds[1] < bounds[3]:
            return bounds
    except (TypeError, ValueError, RuntimeError, SystemError, KeyError):
        pass
    return None


def clipped_rect(dpg, item, mount):
    """Require a live visible item and a verified native ancestry to the mount.

    Non-rectangular structural wrappers are allowed, but the target and mount
    must have positive bounds. Every measurable ancestor clips the target.
    """
    seen = set()
    bounds = None
    current = item
    try:
        while current and current not in seen:
            seen.add(current)
            if not dpg.does_item_exist(current) or not dpg.is_item_shown(current):
                return None
            rect = _rect(dpg, current)
            if current in (item, mount) and rect is None:
                return None
            if current == item and not dpg.is_item_visible(current):
                return None
            if rect is not None:
                bounds = rect if bounds is None else (
                    max(bounds[0], rect[0]), max(bounds[1], rect[1]),
                    min(bounds[2], rect[2]), min(bounds[3], rect[3]),
                )
                if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
                    return None
            if current == mount:
                return bounds if dpg.is_item_visible(mount) else None
            current = dpg.get_item_parent(current)
    except (TypeError, ValueError, RuntimeError, SystemError, KeyError):
        pass
    return None


def contains(bounds, x, y):
    return bounds is not None and bounds[0] <= x < bounds[2] and bounds[1] <= y < bounds[3]
