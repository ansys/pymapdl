# Copyright (C) 2016 - 2026 ANSYS, Inc. and/or its affiliates.
# Copyright (C) 2016 - 2026 Synopsys, Inc. and ANSYS, Inc. All rights reserved.
# SPDX-License-Identifier: MIT
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""Command Status: the name and elapsed time of a long MAPDL command."""

import sys
import threading
import time
from typing import IO, Any, Optional

try:
    from tqdm.auto import tqdm as _tqdm
except ImportError:  # pragma: no cover
    _tqdm = None

DELAY_S = 2.0
REFRESH_S = 0.5
VERBOSE_AND_PROGRESS = (
    "'verbose' and 'progress' cannot be used together: 'verbose' prints "
    "the MAPDL output, and 'progress' replaces it with a status line."
)


class CommandMonitor:
    """Show the Command Status, the command name and elapsed time, while a command runs.

    Nothing is drawn unless the command is still running after ``delay``
    seconds. A background thread redraws the line every ``refresh`` seconds;
    it never calls MAPDL, so it is safe while the gRPC call is in progress.
    """

    def __init__(
        self,
        label: str,
        stream: Optional[IO[str]] = None,
        delay: Optional[float] = None,
        refresh: float = REFRESH_S,
    ) -> None:
        self.label = label.strip().rstrip(",")[:40]
        self._stream = stream if stream is not None else sys.stderr
        self._delay = DELAY_S if delay is None else delay
        self._refresh = refresh
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._bar: Any = None
        self._drawn_text = False
        self._t0 = 0.0

    def __enter__(self) -> "CommandMonitor":
        self._t0 = time.monotonic()
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()
        self._thread.join()
        if time.monotonic() - self._t0 >= self._delay:
            self._draw()
        if self._bar is not None:
            self._bar.close()
        if self._bar is not None or self._drawn_text:
            self._stream.write("\n")

    def _loop(self) -> None:
        if self._done.wait(self._delay):
            return
        while True:
            self._draw()
            if self._done.wait(self._refresh):
                return

    def _draw(self) -> None:
        if _tqdm is None:
            elapsed = time.monotonic() - self._t0
            self._stream.write(f"\r{self.label}: running {elapsed:6.0f} s")
            self._stream.flush()
            self._drawn_text = True
            return
        if self._bar is None:
            # Draw only through refresh(), after start_t is fixed.
            self._bar = _tqdm(
                file=self._stream,
                desc=self.label,
                bar_format="{desc}: running [{elapsed}]",
                delay=float("inf"),
            )
            # The bar is created after the delay; count from the start of the command.
            self._bar.start_t -= time.monotonic() - self._t0
        self._bar.refresh()
