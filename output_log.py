"""Tee console output to the output directory's log.txt."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, TextIO


class TeeStream:
    """Write to the real console/pipe stream and a log file at the same time."""

    def __init__(self, primary: TextIO | None, log: TextIO) -> None:
        self.primary = primary
        self.log = log

    def write(self, text: str) -> int:
        if self.primary is not None:
            try:
                self.primary.write(text)
            except (OSError, ValueError):
                # A lost console or closed pipe must not stop file logging.
                pass
        try:
            self.log.write(text)
        except (OSError, ValueError):
            pass
        return len(text)

    def flush(self) -> None:
        for stream in (self.primary, self.log):
            if stream is None:
                continue
            try:
                stream.flush()
            except (OSError, ValueError):
                pass

    def isatty(self) -> bool:
        try:
            return bool(self.primary is not None and self.primary.isatty())
        except (OSError, ValueError):
            return False

    @property
    def encoding(self) -> str:
        return getattr(self.primary, "encoding", None) or "utf-8"


@contextmanager
def tee_output(log_path: str | Path) -> Iterator[Path]:
    """Mirror Python stdout and stderr to ``log_path`` for one run.

    The log is UTF-8 with LF newlines and is replaced on every run. Original
    streams are always restored, including when generation raises an error.
    """

    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    original_stdout = sys.stdout
    original_stderr = sys.stderr
    with path.open("w", encoding="utf-8", newline="\n") as log:
        sys.stdout = TeeStream(original_stdout, log)
        sys.stderr = TeeStream(original_stderr, log)
        try:
            yield path
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            sys.stdout = original_stdout
            sys.stderr = original_stderr
