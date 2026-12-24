"""Pure responsive layout decisions used by the GTK shell."""

LIBRARY_STACK_BREAKPOINT = 900


def library_layout_mode(width: int) -> str:
    """Return the details-pane arrangement for the available content width."""
    return "stacked" if int(width) < LIBRARY_STACK_BREAKPOINT else "side-by-side"


LIBRARY_GRID_MIN_CARD_WIDTH = 188
LIBRARY_GRID_GAP = 12
LIBRARY_GRID_MAX_COLUMNS = 6

def library_grid_columns(width: int, min_card_width: int = LIBRARY_GRID_MIN_CARD_WIDTH,
                         gap: int = LIBRARY_GRID_GAP, max_columns: int = LIBRARY_GRID_MAX_COLUMNS) -> int:
    """Choose a stable number of library cards for the currently available width."""
    width = max(0, int(width))
    min_card_width = max(1, int(min_card_width))
    gap = max(0, int(gap))
    max_columns = max(1, int(max_columns))
    return max(1, min(max_columns, (width + gap) // (min_card_width + gap)))
