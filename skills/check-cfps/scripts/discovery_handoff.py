"""Bounded JSON exchange between the nightly CFP discovery processes."""

import json
import math
import os
import selectors
import signal
import subprocess
import time
from contextlib import suppress

MAX_OUTPUT_BYTES = 1024 * 1024


def _reject_constant(_value: str) -> None:
    raise ValueError("non-finite JSON number")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        _reject_constant(value)
    return number


def read_child_json(command: list[str], *, timeout: float, kill_tree: bool = False) -> object:
    """Read at most the handoff limit plus one byte, never provider stderr."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=kill_tree
    ) as child:
        assert child.stdout is not None
        fd = child.stdout.fileno()
        output = bytearray()
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(fd, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(command, timeout)
                    chunk = os.read(fd, MAX_OUTPUT_BYTES + 1 - len(output))
                    if not chunk:
                        break
                    output.extend(chunk)
                    if len(output) > MAX_OUTPUT_BYTES:
                        raise OverflowError("discovery output exceeds the handoff limit")
            status = child.wait(timeout=max(0, deadline - time.monotonic()))
            if status:
                raise subprocess.CalledProcessError(status, command)
        except BaseException:
            with suppress(ProcessLookupError):
                if kill_tree:
                    os.killpg(child.pid, signal.SIGKILL)
                else:
                    child.kill()
            raise
    return json.loads(
        output.decode("utf-8"), parse_constant=_reject_constant, parse_float=_finite_float
    )
