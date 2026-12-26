"""Frozen entry point for 检查presamp.exe."""

from __future__ import annotations

import sys
from pathlib import Path


if not getattr(sys, "frozen", False):
    _ROOT = Path(__file__).resolve().parents[1]
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

from windows_packaging.console_support import (
    configure_utf8_stdio,
    pause_if_interactive,
)


def main() -> int:
    import check_presamp

    configure_utf8_stdio()
    code = 1
    try:
        code = check_presamp.main()
    except KeyboardInterrupt:
        print("\n已取消输入。", file=sys.stderr)
        code = 130
    finally:
        pause_if_interactive()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
