#!/usr/bin/env python3
"""Replay an old and a new Jev question over recorded real cases and list every flip.

Run this before a changed question, option set, input shape or model goes
live (skills/jev/references/question-quality.md, Replay and Audit). It makes
two live requests per case, one per version, through skills/jev/jev-client.py,
so it costs TypeSafe calls; nothing is retried.

Inputs:
  --old FILE, --new FILE  one question version each, as JSON:
      {"model": "...", "question": {"type": "choice", "instructions": "...",
       "criteria": {option: description}}, "min_confidence": 0.6,
       "min_probability": {option: p}, "actions": {option: action}}
    or a noul question {"type": "noul", "instructions": "..."} with a
    "cutoff" in [0, 1]: P(yes) >= cutoff reads as "yes".
    Choice routing mirrors the caller's approved mapping; every key is optional:
      "min_confidence" in [0, 1]: a pick below it routes as "low_confidence";
      "min_probability" {option: p}: a pick whose own probability is below its
        threshold routes as "low_confidence";
      "actions" {option: action}: the action each option maps to (default:
        the option name).
    Set "long_context": true in either version to use Jev's extended text
    context for that version. The optional boolean defaults to false.
    A flip is any case whose routed action differs. When both versions ask
    choice questions, a raw choice difference also counts as a flip.
  --cases FILE  JSON Lines, one recorded case per line: {"id", "state"} when both
    versions take the same input, or {"id", "old_state", "new_state"} when the
    input shape changes. Each state is the full input that version's caller sends.

Stdout, one JSON object:
  {"cases": N, "compared": M, "flips": [...], "unavailable": [...]}
  Each flip: {"case", "old": {...}, "new": {...}} with each side's answer and
  its routed outcome under that version's routing. Each
  unavailable entry: {"case", "side": "old"|"new", "error"}: a case Jev could
  not answer is listed, never dropped or counted as agreement.

Exit 0 when every case was compared (flips are reported for a person to
review); 1 when any case was unavailable, so the replay is incomplete and must
be rerun before going live (the JSON report is still printed); 2 on a usage or
input error, with the cause on stderr.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

def _load_client():
    """The co-shipped jev-client.py beside this file, never another copy."""
    spec = importlib.util.spec_from_file_location("jev_client", Path(__file__).resolve().parent / "jev-client.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load jev-client.py beside jev-replay.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


jev = _load_client()

QID = "q"


def load_version(path: str) -> dict:
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path}: cannot read a JSON question file ({type(exc).__name__})") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("question"), dict):
        raise ValueError(f"{path}: needs a \"model\" string and a \"question\" object")
    model = doc.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError(f"{path}: \"model\" must be a nonempty string")
    if not isinstance(doc.get("long_context", False), bool):
        raise ValueError(f"{path}: \"long_context\" must be a boolean")
    question = doc["question"]
    jev._check_questions({QID: question})
    if question["type"] == "noul":
        cutoff = jev._unit(doc.get("cutoff"))
        if cutoff is None:
            raise ValueError(f"{path}: a noul question needs a \"cutoff\" in [0, 1]")
        doc["cutoff"] = cutoff
    else:
        if "min_confidence" in doc:
            floor = jev._unit(doc["min_confidence"])
            if floor is None:
                raise ValueError(f"{path}: \"min_confidence\" must be in [0, 1]")
            doc["min_confidence"] = floor
        options = question["criteria"]
        thresholds = doc.get("min_probability", {})
        if not isinstance(thresholds, dict) or not set(thresholds) <= set(options) or any(
            jev._unit(p) is None for p in thresholds.values()
        ):
            raise ValueError(f"{path}: \"min_probability\" maps offered options to values in [0, 1]")
        actions = doc.get("actions", {})
        if not isinstance(actions, dict) or not set(actions) <= set(options) or not all(
            isinstance(a, str) and a for a in actions.values()
        ):
            raise ValueError(f"{path}: \"actions\" maps offered options to nonempty action names")
    return doc


def load_cases(path: str) -> list:
    cases = []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"{path}: cannot read cases ({type(exc).__name__})") from None
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            case = json.loads(line)
        except ValueError:
            raise ValueError(f"{path}:{number}: not JSON") from None
        if not isinstance(case, dict) or not isinstance(case.get("id"), str):
            raise ValueError(f"{path}:{number}: needs an \"id\" string")
        shared = case.get("state")
        old_state, new_state = case.get("old_state", shared), case.get("new_state", shared)
        if not isinstance(old_state, dict) or not isinstance(new_state, dict):
            raise ValueError(f"{path}:{number}: needs a \"state\" object, or \"old_state\" and \"new_state\" objects")
        cases.append({"id": case["id"], "old": old_state, "new": new_state})
    if not cases:
        raise ValueError(f"{path}: no cases")
    return cases


def answer(version: dict, state: dict, transport=None) -> dict:
    """The version's answer plus the outcome its caller would route."""
    result = jev.ask(
        state, {QID: version["question"]}, model=version["model"],
        long_context=version.get("long_context", False), transport=transport,
    )[QID]
    if version["question"]["type"] == "noul":
        return {"p": result, "routed": "yes" if result >= version["cutoff"] else "no"}
    pick = result["choice"]
    floor = version.get("min_confidence")
    threshold = version.get("min_probability", {}).get(pick)
    if (floor is not None and result["confidence"] < floor) or (
        threshold is not None and result["probabilities"][pick] < threshold
    ):
        routed = "low_confidence"
    else:
        routed = version.get("actions", {}).get(pick, pick)
    return {**result, "routed": routed}


def replay(old: dict, new: dict, cases: list, transport=None) -> dict:
    both_choice = old["question"]["type"] == new["question"]["type"] == "choice"
    flips, unavailable, compared = [], [], 0
    for case in cases:
        results = {}
        for side, version in (("old", old), ("new", new)):
            try:
                results[side] = answer(version, case[side], transport)
            except jev.JevUnavailable as exc:
                unavailable.append({"case": case["id"], "side": side, "error": str(exc)})
            except ValueError as exc:
                raise ValueError(f"case {case['id']} ({side}): {exc}") from None
        if len(results) != 2:
            continue
        compared += 1
        old_r, new_r = results["old"], results["new"]
        if old_r["routed"] != new_r["routed"] or (both_choice and old_r["choice"] != new_r["choice"]):
            flips.append({"case": case["id"], "old": old_r, "new": new_r})
    return {"cases": len(cases), "compared": compared, "flips": flips, "unavailable": unavailable}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Replay old and new Jev questions over recorded cases.")
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--cases", required=True)
    args = parser.parse_args(argv)
    try:
        old, new = load_version(args.old), load_version(args.new)
        report = replay(old, new, load_cases(args.cases))
    except ValueError as exc:
        sys.stderr.write(f"jev-replay: {exc}\n")
        return 2
    json.dump(report, sys.stdout)
    sys.stdout.write("\n")
    if report["unavailable"]:
        sys.stderr.write(
            f"jev-replay: {len(report['unavailable'])} answer(s) unavailable; the replay is incomplete, rerun it before going live\n"
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
