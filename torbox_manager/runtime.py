"""Small pre-GTK runtime workarounds that can be unit-tested without PyGObject."""
from __future__ import annotations
import os
from collections.abc import MutableMapping


def configure_gtk_input_method(environ: MutableMapping[str, str] | None = None) -> None:
    """Avoid a reproducible GTK4/X11 + IBus crash while respecting other IM modules.

    Set TORBOX_MANAGER_USE_SYSTEM_IM=1 to leave GTK_IM_MODULE and desktop defaults
    untouched. An explicitly configured non-IBus module is also preserved.
    """
    env = os.environ if environ is None else environ
    if env.get("TORBOX_MANAGER_USE_SYSTEM_IM", "").strip() == "1":
        return
    selected = env.get("GTK_IM_MODULE", "").strip()
    if not selected or "ibus" in {part.strip().casefold() for part in selected.split(":")}:
        env["GTK_IM_MODULE"] = "gtk-im-context-simple"
