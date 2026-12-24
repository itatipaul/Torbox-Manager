"""External media-player discovery and launch helpers (independent of GTK)."""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
from collections.abc import Callable

from .hostenv import host_env
from .transfers import player_plan
from .settings import parse_player_command


class PlayerUnavailableError(FileNotFoundError):
    """The configured player executable cannot be found on this system."""


def find_player(command: str, *, which: Callable[[str], str | None] = shutil.which) -> str:
    """Resolve a configured executable name or validate a configured absolute path."""
    executable = parse_player_command(command)
    if "/" in executable:
        # parse_player_command already requires absolute paths to be regular executable files.
        return executable
    resolved = which(executable)
    if not resolved:
        raise PlayerUnavailableError(executable)
    return resolved


def launch_player(command: str, title: str, url: str, *, popen: Callable = subprocess.Popen):
    """Start the selected player without a shell or inherited application stdio."""
    executable = find_player(command)
    argv, stdin_text = player_plan(executable, title, url)
    process = popen(argv, stdin=subprocess.PIPE if stdin_text else subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, start_new_session=True, env=host_env())
    if stdin_text:
        try:
            process.stdin.write(stdin_text.encode("utf-8")); process.stdin.close()
        except (OSError, ValueError):
            pass        # the player already exited; watch_player reports the failure
    return process


def watch_player(process, on_quick_failure: Callable[[int], None], *, quick_seconds: float = 20.0,
                 clock: Callable[[], float] = time.monotonic) -> threading.Thread:
    """Reap the player process (no zombie left behind) and report a fast failure.

    The player's output is deliberately discarded (it can contain the signed link), so the exit
    code is the only signal we have: a non-zero exit within `quick_seconds` almost always means the
    link expired or the file could not be opened. Normal playback that ends later is not reported.
    """
    started = clock()
    def run():
        try: code = process.wait()
        except Exception: return
        if code != 0 and clock() - started < quick_seconds:
            try: on_quick_failure(int(code))
            except Exception: pass
    thread = threading.Thread(target=run, daemon=True, name="torbox-player-watch")
    thread.start()
    return thread
