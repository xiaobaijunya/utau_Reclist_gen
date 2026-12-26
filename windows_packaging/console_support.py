"""Keep console output readable when an EXE is started by double-clicking."""

from __future__ import annotations

import os
import sys


def configure_utf8_stdio() -> None:
    """Use UTF-8 for redirected input/output just like ``python -X utf8``.

    PyInstaller's frozen interpreter ignores ``PYTHONUTF8``. Without this,
    piped Chinese paths use the legacy Windows code page and are corrupted.
    An interactive Windows console is already Unicode-capable and accepts
    the same reconfiguration.
    """

    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            # Some hosts replace stdio with non-reconfigurable wrappers.
            pass


def pause_if_interactive() -> None:
    """Wait for Enter only when both standard input and output are a terminal.

    Redirected/piped runs (for example scripts or automated tests) return
    immediately. Setting ``UTAU_RECLIST_NO_PAUSE=1`` also disables the pause.
    """

    if os.environ.get("UTAU_RECLIST_NO_PAUSE") == "1":
        return
    try:
        if (
            sys.stdin is None
            or sys.stdout is None
            or not sys.stdin.isatty()
            or not sys.stdout.isatty()
        ):
            return
    except (OSError, ValueError):
        return
    try:
        input("\n按 Enter 键关闭窗口……")
    except (EOFError, KeyboardInterrupt, OSError):
        pass
