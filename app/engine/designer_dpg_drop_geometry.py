"""Viewport-space, clipped Dear PyGui designer geometry."""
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


def visible_or_shown(dpg, item):
    """Some native containers omit the optional visible state field.

    An explicitly hidden item is never eligible. Missing visibility is not
    itself a hidden-state signal; hit testing must still prove positive,
    clipped geometry and ancestry, and palette presses require native hover.
    """
    if not dpg.does_item_exist(item) or not dpg.is_item_shown(item):
        return False
    try:
        return bool(dpg.is_item_visible(item))
    except KeyError as exc:
        if exc.args != ("visible",):
            raise
        return True


def _clips_descendants(dpg, item):
    """Only actual clip regions, not header/flow widgets, bound child geometry.

    Dear PyGui reports a collapsing header's *header strip* and sometimes
    only a group's own layout rectangle in its item state. Neither rectangle
    is a child clipping boundary. Unknown types retain conservative clipping.
    """
    get_info = getattr(dpg, "get_item_info", None)
    if get_info is None:
        return True  # Older/simulated adapters retain conservative policy.
    try:
        item_type = str(get_info(item).get("type", "")).rsplit("::", 1)[-1]
    except (AttributeError, TypeError, ValueError, RuntimeError, SystemError, KeyError):
        return True
    return item_type not in {"mvGroup", "mvCollapsingHeader"}


def _sparse_child_window_mount(dpg, mount):
    """Identify the precise missing native child-window rect_min field.

    Do not interpret zero/invalid geometry, missing rect_max, or unrelated
    state failures as permission to bypass the enclosing window's clip.
    """
    try:
        kind = str(dpg.get_item_info(mount).get("type", "")).rsplit("::", 1)[-1]
        if kind != "mvChildWindow":
            return False
        dpg.get_item_rect_min(mount)
    except KeyError as exc:
        return exc.args == ("rect_min",)
    except (AttributeError, TypeError, ValueError, RuntimeError, SystemError):
        pass
    return False


def clipped_rect(dpg, item, mount, *, native_hover=False,
                 captured_pointer=None):
    """Require measured target, shown ancestry and applicable native clipping.

    An actual native-hovered item may tolerate a missing child-window rect_min.
    While an *already owned* palette drag is in progress, the preview host may
    also supply its current pointer position. This permits exact geometric
    target hit testing when Dear ImGui suppresses hover on an active drag.
    Other callers remain strict; no ancestor promotion or unbounded geometry.
    """
    seen = set()
    bounds = None
    current = item
    try:
        while current and current not in seen:
            seen.add(current)
            if not dpg.does_item_exist(current) or not dpg.is_item_shown(current):
                return None
            clips = current in (item, mount) or _clips_descendants(dpg, current)
            rect = _rect(dpg, current) if clips else None
            if current == mount and rect is None:
                if bounds is not None and _sparse_child_window_mount(dpg, mount):
                    hover_proven = native_hover and dpg.is_item_hovered(item)
                    capture_proven = (
                        captured_pointer is not None
                        and len(captured_pointer) == 2
                        and contains(bounds, *captured_pointer)
                    )
                    if hover_proven or capture_proven:
                        return bounds if visible_or_shown(dpg, mount) else None
                return None
            if current == item and rect is None:
                return None
            if current == item and not visible_or_shown(dpg, current):
                return None
            if rect is not None:
                bounds = rect if bounds is None else (
                    max(bounds[0], rect[0]), max(bounds[1], rect[1]),
                    min(bounds[2], rect[2]), min(bounds[3], rect[3]),
                )
                if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
                    return None
            if current == mount:
                return bounds if visible_or_shown(dpg, mount) else None
            current = dpg.get_item_parent(current)
    except (TypeError, ValueError, RuntimeError, SystemError, KeyError):
        pass
    return None


def contains(bounds, x, y):
    return bounds is not None and bounds[0] <= x < bounds[2] and bounds[1] <= y < bounds[3]
