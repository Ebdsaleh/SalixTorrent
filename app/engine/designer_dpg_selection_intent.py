"""Translate Dear PyGui modifier state into existing selection intent."""


def selection_mode(dpg):
    def down(*names):
        return any(dpg.is_key_down(key) for name in names
                   if (key := getattr(dpg, name, None)) is not None)

    if down("mvKey_LControl", "mvKey_RControl", "mvKey_Control"):
        return "toggle"
    if down("mvKey_LShift", "mvKey_RShift"):
        return "add"
    return "replace"


def dispatch_selection(callback, node_id, mode):
    if mode == "replace":
        return callback(node_id)
    return callback(node_id, mode=mode)
