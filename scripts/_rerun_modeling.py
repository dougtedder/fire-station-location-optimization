"""Wrap `python -m fire_station_modeling.cli run` and strip known-benign shutdown noise.

joblib's loky resource tracker prints scary KeyError tracebacks during
interpreter shutdown on Windows (https://github.com/joblib/loky issues for
context). They are cosmetic — the pipeline has already finished and all
outputs are on disk by the time these print. We filter them so the user
doesn't see tracebacks in a successful run.

Run via scripts/RerunModeling.bat, not directly.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path


# A "benign" traceback block is one whose final exception line matches any
# of these patterns. We buffer Traceback...exception blocks and drop them
# if-and-only-if the exception line is on this list — real exceptions get
# through untouched.
BENIGN_EXCEPTION_PATTERNS = [
    re.compile(r"^KeyError:.*joblib_memmapping_folder"),
    re.compile(r"^KeyError:.*loky"),
]

# Single-line noise we drop unconditionally.
BENIGN_SINGLE_LINE_PATTERNS = [
    re.compile(r"Proactor event loop does not implement add_reader"),
    re.compile(r"^\s*self\._get_loop\(\)\s*$"),
    re.compile(r"_future\.py:\d+: RuntimeWarning:"),
]


def is_benign_single_line(line: str) -> bool:
    return any(p.search(line) for p in BENIGN_SINGLE_LINE_PATTERNS)


def is_benign_exception(line: str) -> bool:
    return any(p.match(line) for p in BENIGN_EXCEPTION_PATTERNS)


def filter_stream(raw_lines):
    """Yield lines from raw_lines, dropping benign loky/zmq shutdown noise.

    Tracebacks are buffered; we only drop a block if its final exception
    line is on the benign list. Anything else passes through.
    """
    buffer: list[str] = []
    in_traceback = False

    for line in raw_lines:
        if line.startswith("Traceback (most recent call last):"):
            # Flush any prior buffer untouched (shouldn't happen in well-formed
            # output, but guard against it).
            yield from buffer
            buffer = [line]
            in_traceback = True
            continue

        if in_traceback:
            buffer.append(line)
            # A traceback ends with a line that is NOT indented and matches
            # `ExceptionName: ...`. (Lines inside are indented or are the
            # caret/squiggle markers.)
            if line and not line[0].isspace() and ":" in line and not line.startswith("Traceback"):
                # We've just appended the exception line. Decide whether to
                # drop the whole block.
                if is_benign_exception(line):
                    buffer = []  # drop
                else:
                    yield from buffer
                    buffer = []
                in_traceback = False
            continue

        if is_benign_single_line(line):
            continue

        yield line

    # If we exit mid-traceback (shouldn't happen), flush.
    yield from buffer


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    py = Path(sys.executable)

    cmd = [str(py), "-m", "fire_station_modeling.cli", "run"]

    # Run the CLI with stdout/stderr merged so we can filter in one stream
    # and preserve ordering.
    proc = subprocess.Popen(
        cmd,
        cwd=str(repo_root),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    assert proc.stdout is not None
    for cleaned in filter_stream(line.rstrip("\n") for line in proc.stdout):
        print(cleaned, flush=True)

    return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
