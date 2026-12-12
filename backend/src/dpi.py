"""DPI stage checks, shared by the OpenRazer service and the mock devices."""

MIN_DPI = 100
# Razer mice keep up to five stages in their own memory (the razermouse driver's limit too);
# the DPI button steps through them.
MAX_STAGES = 5


def check_stages(stages, max_dpi):
    """The stages as [(x, y)] ints, or ValueError saying what's wrong with them."""
    if not isinstance(stages, (list, tuple)) or not 1 <= len(stages) <= MAX_STAGES:
        raise ValueError(f"A mouse has 1 to {MAX_STAGES} DPI stages")
    checked = []
    for number, stage in enumerate(stages, 1):
        try:
            x, y = (int(v) for v in stage)
        except (TypeError, ValueError):
            raise ValueError(f"DPI stage {number} must be two numbers, X and Y")
        if not (MIN_DPI <= x <= max_dpi and MIN_DPI <= y <= max_dpi):
            raise ValueError(f"DPI stage {number} must be between {MIN_DPI} and {max_dpi} DPI")
        checked.append((x, y))
    return checked
