"""Bounded JSON exchange for the nightly CFP discovery subprocesses."""

import json
import math
import os
import selectors
import signal
import subprocess
import time
from contextlib import suppress

# NanoClaw's stdout retention limit. The precheck emits ASCII, so its
# character count matches the byte count used for child pipes.
MAX_OUTPUT_BYTES = 1024 * 1024
NIGHTLY_RESPONSE_MAX_BYTES = 4 * 1024 * 1024
MAX_STDERR_BYTES = 4096

# Only whole, fixed diagnostics from the local children cross the boundary.
# Arbitrary provider bodies, URLs, exception strings and tracebacks do not.
SPEAKER_KEY_MISSING = "discover-open-cfps: SESSIONIZE_SPEAKER_KEY is unset"
SPEAKER_HTTP_FAILURE = "discover-open-cfps: Sessionize rejected the request"
SPEAKER_TRANSPORT_FAILURE = "discover-open-cfps: Sessionize request did not complete"
SPEAKER_INVALID_RESPONSE = "discover-open-cfps: Sessionize returned an invalid response"
SPEAKER_OVERSIZE = "discover-open-cfps: Sessionize response exceeds the nightly size limit"
_SAFE_DIAGNOSTICS = {
    SPEAKER_KEY_MISSING: "Restore the speaker key in the skill environment.",
    SPEAKER_HTTP_FAILURE: "Check the speaker key and Sessionize endpoint.",
    SPEAKER_TRANSPORT_FAILURE: "Check connectivity to Sessionize.",
    SPEAKER_INVALID_RESPONSE: "Check the Sessionize response format.",
    SPEAKER_OVERSIZE: "Check the Sessionize response size before running again.",
}


def _reject_constant(_value: str) -> None:
    raise ValueError("non-finite JSON number")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        _reject_constant(value)
    return number


def _safe_child_error(raw: bytearray, *, truncated: bool) -> str:
    line = raw.decode("utf-8", errors="replace").rstrip("\n")
    if not truncated and line in _SAFE_DIAGNOSTICS:
        return f"{line}. {_SAFE_DIAGNOSTICS[line]}"
    if truncated:
        output = "Child diagnostics exceeded the capture limit and were redacted."
    elif raw:
        output = "Unrecognized child diagnostics were redacted."
    else:
        output = "The child emitted no diagnostic."
    return f"{output} Check the discovery script installation and provider health."


def describe_child_failure(exc: Exception) -> str:
    if isinstance(exc, subprocess.CalledProcessError):
        return f"failed (exit {exc.returncode}). {exc.stderr}"
    if isinstance(exc, subprocess.TimeoutExpired):
        return "timed out. Check provider connectivity."
    if isinstance(exc, OverflowError):
        return "output exceeds the handoff limit. Check discovery response size."
    if isinstance(exc, OSError):
        return f"could not run (errno {exc.errno}). Check the discovery script installation."
    return "returned an invalid handoff. Check the discovery script and report format."


def read_child_json(command: list[str], *, timeout: float) -> object:
    """Read bounded stdout and stderr under one deadline; expose only safe errors."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True
    ) as child:
        assert child.stdout is not None and child.stderr is not None
        output = bytearray()
        errors = bytearray()
        truncated = False
        finished = False
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ, True)
                selector.register(child.stderr, selectors.EVENT_READ, False)
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not (ready := selector.select(remaining)):
                        raise subprocess.TimeoutExpired(command, timeout)
                    for key, _ in ready:
                        chunk = os.read(key.fd, 4096)
                        if not chunk:
                            selector.unregister(key.fd)
                        elif key.data:
                            if len(output) + len(chunk) > MAX_OUTPUT_BYTES:
                                raise OverflowError("discovery output exceeds the handoff limit")
                            output.extend(chunk)
                        else:
                            space = MAX_STDERR_BYTES - len(errors)
                            errors.extend(chunk[:space])
                            truncated |= len(chunk) > space
            status = child.wait(timeout=max(0, deadline - time.monotonic()))
            finished = status == 0
        finally:
            if not finished:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
        if status:
            raise subprocess.CalledProcessError(
                status, command, stderr=_safe_child_error(errors, truncated=truncated)
            )
    return json.loads(
        output.decode("utf-8"), parse_constant=_reject_constant, parse_float=_finite_float
    )
