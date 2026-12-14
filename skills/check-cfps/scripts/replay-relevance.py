#!/usr/bin/env python3
"""Compare recorded old and new Jev responses without network or state changes.

Each JSONL row contains slug, old_answers (Noul + Choice), new_answers
(two Choices), and optional shadow_active, evidence_truncated and
page_unavailable booleans. Flags default to false. Use null for an
unavailable response.
See references/jev-relevance.md for recording and output details.
"""

import argparse
import importlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
gate = importlib.import_module("relevance-gate")


def summarize(
    answers, *, legacy: bool, shadow_active: bool, evidence_truncated: bool, page_unavailable: bool
) -> dict:
    if answers is None:
        return {"verdict": "model", "confidence": None, "reason": "unavailable"}
    try:
        result = gate.evaluate_answers(answers, legacy=legacy)
    except (ValueError, KeyError, TypeError, gate.JevUnavailable):
        return {"verdict": "model", "confidence": None, "reason": "invalid"}
    fit = result["fit"]
    fit_choice = (
        ("fit" if fit > 0.5 else "poor_fit" if fit < 0.5 else None)
        if legacy
        else (result["fit_choice"])
    )
    fit_confidence = max(fit, 1 - fit) if legacy else max(result["fit_probabilities"].values())
    kind_probabilities = result["probabilities"]
    return {
        "verdict": gate.effective_verdict(
            result,
            shadow_active=shadow_active,
            evidence_truncated=evidence_truncated,
            page_unavailable=page_unavailable,
        ),
        "confidence": {"fit": fit_confidence, "kind": max(kind_probabilities.values())},
        "fit_choice": fit_choice,
        "kind_choice": gate.winner(kind_probabilities),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recorded_cases", type=Path)
    args = parser.parse_args(argv)
    _line_number = 0
    try:
        with args.recorded_cases.open(encoding="utf-8") as rows:
            for _line_number, line in enumerate(rows, 1):
                record = json.loads(line)
                slug = record["slug"]
                routing_flags = {
                    flag: record.get(flag, False)
                    for flag in ("shadow_active", "evidence_truncated", "page_unavailable")
                }
                if not isinstance(slug, str) or not slug:
                    raise ValueError("invalid slug")
                if any(not isinstance(value, bool) for value in routing_flags.values()):
                    raise ValueError("invalid routing flag")
                old = summarize(record["old_answers"], legacy=True, **routing_flags)
                new = summarize(record["new_answers"], legacy=False, **routing_flags)
                print(
                    json.dumps(
                        {
                            "slug": slug,
                            "old": old,
                            "new": new,
                            "flipped": old["verdict"] != new["verdict"],
                        }
                    )
                )
    except OSError:
        print("replay-relevance: could not read recorded cases", file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, RecursionError):
        print(f"replay-relevance: invalid case on line {_line_number}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
