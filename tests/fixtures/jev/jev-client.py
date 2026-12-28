#!/usr/bin/env python3
"""The standard TypeSafe System One (Jev) client for bounded classifications.

Standard library only. One request per call, never retried. `ask` sends one
System One request with any mix of `noul` and `choice` questions and returns
each question's validated answer. `nouls` and `choice` are shortcuts for the
common single-type requests.

Answers are checked against the documented contract before they are returned:
the response names the requested model, answers exactly the questions asked
with the type asked, every probability and confidence lies in [0, 1], a
choice picks one of the offered options, and its probabilities name every
option and no other.

Auth, picked from the environment on every request:
  - `TYPESAFE_API_KEY` set and non-empty: sent as `Authorization: Bearer`.
  - otherwise: no Authorization header, for a gateway that injects the key on
    the wire (e.g. OneCLI through `HTTPS_PROXY` and its mounted CA).
The key never appears in an error message.

Every failure raises `JevUnavailable`: a network failure, an HTTP status other
than 200 (a rate limit included), an oversized body, a redirect, or an answer
outside the contract. Its message names the cause and never carries the
request, the response body or the key, any of which can echo private state.
A caller routes `JevUnavailable` to its recorded fallback, never to a retry or
a silent default answer (skills/jev/references/question-quality.md).
`outage` is true only when Jev could not answer at all: a network failure or
timeout, a rate limit (429) or a server error (5xx). Every other failure,
including any answer that came back unusable, has `outage` false.

Images (`choice` only, TypeSafe's beta image input) go as base64 PNG or JPEG
`assets` keyed by the reference string the state uses, behind the
`TypeSafe-Danger-Zone-Images: true` header (https://docs.typesafe.ai/images).
`long_context=True` adds `TypeSafe-Danger-Zone-Long-Context: true` to a text
request.

Every caller supplies its model; there is no default.

Library use (load by path; the file name has a hyphen):
    spec = importlib.util.spec_from_file_location("jev_client", PATH)

CLI (a live probe; the state is a JSON object):
    jev-client.py --model MODEL --state JSON --question ID=INSTRUCTIONS [--question ...]
    jev-client.py --model MODEL --state JSON --question ID=INSTRUCTIONS --criteria JSON

Stdout: `{"model", "nouls": {id: p}}`, or with `--criteria` (one question, a
JSON object of option -> description) `{"model", "choice": {"choice",
"probabilities", "confidence"}}`. Exit 0 on an answer; 1 when Jev is
unavailable, with the cause on stderr; 2 on a usage error.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import math
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable

ENDPOINT = "https://api.typesafe.ai/v1/systemone"
TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 65_536
MAX_ERROR_BYTES = 4096
KEY_ENV = "TYPESAFE_API_KEY"
IMAGES_HEADER = "TypeSafe-Danger-Zone-Images"
LONG_CONTEXT_HEADER = "TypeSafe-Danger-Zone-Long-Context"
IMAGE_FORMATS = ("png", "jpg")
OFF_CONTRACT = "TypeSafe answered outside its documented contract"

# (url, body, headers, timeout) -> (status, body bytes)
Transport = Callable[[str, bytes, dict, float], "tuple[int, bytes]"]


class JevUnavailable(Exception):
    """Jev gave no usable answer. The message, HTTP status and outage flag are safe to log.

    `outage` is true only for a network failure or timeout, a 429 or a 5xx.
    """

    def __init__(self, message: str, *, http_status: int | None = None, outage: bool = False):
        super().__init__(message)
        self.http_status = http_status
        self.outage = outage


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an off-contract answer, never followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urllib_transport(url: str, body: bytes, headers: dict, timeout: float) -> tuple[int, bytes]:
    """POST through the environment's proxy. Raises OSError on a network failure."""
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return response.status, response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        # Only a 400 body is read, bounded, to recognise a request-size limit.
        with exc:
            if exc.code != 400:
                return exc.code, b""
            try:
                return exc.code, exc.read(MAX_ERROR_BYTES + 1)
            except (OSError, http.client.HTTPException):
                return exc.code, b""


def _unit(p) -> float | None:
    """`p` as a float in [0, 1], else None."""
    if not isinstance(p, (int, float)) or isinstance(p, bool):
        return None
    # Range first: an integer too large for a float makes isfinite raise.
    if not 0 <= p <= 1 or not math.isfinite(p):
        return None
    return float(p)


def _strict_json(value, where: str) -> None:
    """Refuse anything json.dumps would coerce or reject: only string object
    keys, lists (never tuples), strings, booleans, None, ints and finite floats."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{where} has a non-string object key {key!r}")
            _strict_json(item, where)
    elif isinstance(value, list):
        for item in value:
            _strict_json(item, where)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{where} holds a non-finite number")
    elif value is not None and not isinstance(value, (str, bool, int)):
        raise ValueError(f"{where} holds a non-JSON value of type {type(value).__name__}")


def _check_questions(questions: dict) -> None:
    """Refuse a malformed question set before anything is sent."""
    if not isinstance(questions, dict) or not questions:
        raise ValueError("ask at least one question")
    for qid, question in questions.items():
        if not isinstance(qid, str) or not qid:
            raise ValueError("each question id must be a nonempty string")
        if not isinstance(question, dict) or question.get("type") not in ("noul", "choice"):
            raise ValueError(f"question {qid!r} must be a noul or choice question object")
        text = question.get("instructions")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"question {qid!r} needs nonempty instructions")
        if question["type"] == "choice":
            criteria = question.get("criteria")
            if not isinstance(criteria, dict) or not criteria:
                raise ValueError(f"choice question {qid!r} needs at least one option")
            for option, description in criteria.items():
                if not isinstance(option, str) or not option or not isinstance(description, (str, dict)):
                    raise ValueError(
                        f"choice question {qid!r} maps each option name to its description, a string or JSON object"
                    )


def _read_choice(answer: dict, criteria: dict) -> dict:
    picked, confidence = answer.get("choice"), _unit(answer.get("confidence"))
    probabilities = answer.get("probabilities")
    if (
        not isinstance(picked, str)
        or picked not in criteria
        or confidence is None
        or not isinstance(probabilities, dict)
        or set(probabilities) != set(criteria)
    ):
        raise JevUnavailable(OFF_CONTRACT)
    out = {}
    for option, p in probabilities.items():
        unit = _unit(p)
        if unit is None:
            raise JevUnavailable(OFF_CONTRACT)
        out[option] = unit
    return {"choice": picked, "probabilities": out, "confidence": confidence}


def _read_answers(response, questions: dict, model: str) -> dict:
    if not isinstance(response, dict) or response.get("model") != model:
        raise JevUnavailable(OFF_CONTRACT)
    answers = response.get("answers")
    if not isinstance(answers, dict) or set(answers) != set(questions):
        raise JevUnavailable(OFF_CONTRACT)
    out = {}
    for qid, question in questions.items():
        answer = answers[qid]
        if not isinstance(answer, dict) or answer.get("type") != question["type"]:
            raise JevUnavailable(OFF_CONTRACT)
        if question["type"] == "noul":
            p = _unit(answer.get("noul"))
            if p is None:
                raise JevUnavailable(OFF_CONTRACT)
            out[qid] = p
        else:
            out[qid] = _read_choice(answer, question["criteria"])
    return out


def ask(
    state: object,
    questions: dict,
    *,
    model: str,
    transport: Transport | None = None,
    timeout: float = TIMEOUT_SECONDS,
    images: dict | None = None,
    long_context: bool = False,
) -> dict:
    """Ask `questions` (id -> `{"type": "noul", "instructions"}` or
    `{"type": "choice", "instructions", "criteria": {option: description}}`)
    about `state` in one request.

    A choice option's description is a string or a JSON object (e.g. structured
    route facts); an object is sent unchanged and must be strict JSON.

    Returns id -> P(yes) for a noul, or id -> `{"choice", "probabilities",
    "confidence"}` for a choice. `images` maps each reference string the state
    uses to `(format, bytes)`, format `png` or `jpg`; it needs at least one
    choice question. Raises ValueError on a malformed call before sending, and
    JevUnavailable when no usable answer comes back."""
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must be a nonempty string")
    if not isinstance(state, dict):
        raise ValueError("state must be a JSON object")
    _check_questions(questions)
    try:
        _strict_json(state, "the state")
        _strict_json(questions, "the questions")
    except RecursionError:
        raise ValueError("the request is nested too deeply or refers to itself") from None
    request = {"state": state, "model": model, "questions": questions}
    headers = {"Content-Type": "application/json"}
    if images:
        if not any(q["type"] == "choice" for q in questions.values()):
            raise ValueError("images ride only on a request with a choice question")
        if not isinstance(images, dict):
            raise ValueError("images must map each reference string to (format, bytes)")
        assets = {}
        for reference, entry in images.items():
            if (
                not isinstance(reference, str)
                or not isinstance(entry, tuple)
                or len(entry) != 2
                or entry[0] not in IMAGE_FORMATS
                or not isinstance(entry[1], (bytes, bytearray))
            ):
                raise ValueError(f"image {reference!r} must be (png|jpg, bytes)")
            fmt, data = entry
            assets[reference] = {
                "type": "image",
                "format": fmt,
                "data_base64": base64.b64encode(data).decode("ascii"),
            }
        request["assets"] = assets
        headers[IMAGES_HEADER] = "true"
    elif long_context:
        headers[LONG_CONTEXT_HEADER] = "true"
    key = os.environ.get(KEY_ENV, "")
    via = "directly" if key else "through the key-injecting gateway"
    if key:
        headers["Authorization"] = "Bearer " + key
    try:
        body = json.dumps(request, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"the request is not strict JSON ({type(exc).__name__})") from None
    send = transport or urllib_transport
    try:
        status, data = send(ENDPOINT, body, headers, timeout)
    except OSError as exc:
        raise JevUnavailable(f"cannot reach TypeSafe {via} ({type(exc).__name__})", outage=True) from None
    except (ValueError, http.client.HTTPException) as exc:
        raise JevUnavailable(f"TypeSafe gave no usable reply {via} ({type(exc).__name__})") from None
    if status == 401:
        hint = (
            f"check that {KEY_ENV} holds a valid key"
            if key
            else f"no key was injected; set {KEY_ENV}, or check HTTPS_PROXY and the gateway's vault entry"
        )
        raise JevUnavailable(f"TypeSafe refused the request (HTTP 401); {hint}", http_status=status)
    if status != 200:
        reason = f"TypeSafe answered HTTP {status}"
        if status == 400 and len(data) <= MAX_ERROR_BYTES:
            try:
                failure = json.loads(data)
            except (UnicodeDecodeError, ValueError, RecursionError):
                failure = None
            detail = failure.get("detail") if isinstance(failure, dict) else None
            if isinstance(detail, dict) and detail.get("error_type") == "max_tokens_exceeded":
                reason += " (max_tokens_exceeded). Reduce the submitted context before a later request."
        raise JevUnavailable(reason, http_status=status, outage=status == 429 or 500 <= status < 600)
    if len(data) > MAX_RESPONSE_BYTES:
        raise JevUnavailable(f"TypeSafe's answer exceeded {MAX_RESPONSE_BYTES} bytes")
    try:
        response = json.loads(data)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise JevUnavailable(OFF_CONTRACT) from None
    return _read_answers(response, questions, model)


def nouls(state: dict, questions: dict, *, model: str, **kwargs) -> dict:
    """P(yes) per question id; `questions` maps each id to its instructions."""
    if not isinstance(questions, dict) or not questions:
        raise ValueError("ask at least one question")
    asked = {qid: {"type": "noul", "instructions": text} for qid, text in questions.items()}
    return ask(state, asked, model=model, **kwargs)


def choice(state: dict, qid: str, instructions: str, criteria: dict, *, model: str, **kwargs) -> dict:
    """`{"choice", "probabilities", "confidence"}` for one choice question;
    `criteria` maps each option to its description."""
    asked = {qid: {"type": "choice", "instructions": instructions, "criteria": criteria}}
    return ask(state, asked, model=model, **kwargs)[qid]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Ask Jev noul questions, or one choice question.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--question", action="append", required=True, metavar="ID=INSTRUCTIONS")
    parser.add_argument("--criteria", help="a JSON object of option -> description")
    args = parser.parse_args(argv)
    try:
        state = json.loads(args.state)
    except json.JSONDecodeError as exc:
        parser.error(f"--state is not JSON: {exc}")
    questions = {}
    for item in args.question:
        qid, sep, text = item.partition("=")
        if not sep or not qid or not text:
            parser.error(f"--question takes ID=INSTRUCTIONS, got {item!r}")
        if qid in questions:
            parser.error(f"--question id {qid!r} is given more than once")
        questions[qid] = text
    criteria = None
    if args.criteria is not None:
        try:
            criteria = json.loads(args.criteria)
        except json.JSONDecodeError as exc:
            parser.error(f"--criteria is not JSON: {exc}")
        if not isinstance(criteria, dict) or not criteria:
            parser.error("--criteria takes a non-empty JSON object of option -> description")
        if len(questions) != 1:
            parser.error("--criteria takes exactly one --question")
    try:
        if args.criteria is None:
            out = {"model": args.model, "nouls": nouls(state, questions, model=args.model)}
        else:
            ((qid, text),) = questions.items()
            out = {"model": args.model, "choice": choice(state, qid, text, criteria or {}, model=args.model)}
    except ValueError as exc:
        parser.error(str(exc))
    except JevUnavailable as exc:
        sys.stderr.write(f"jev-client: {exc}\n")
        return 1
    json.dump(out, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
