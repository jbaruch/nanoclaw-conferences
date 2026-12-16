#!/usr/bin/env python3
"""Migrate CFP edition records under the shared state lock.

Prints JSON with total and stamped counts. A failed migration leaves the
state file intact and reports an actionable diagnostic.
"""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

sibling = Path(__file__).with_name("commit-state.py")
spec = importlib.util.spec_from_file_location("cfp_commit_state", sibling)
if spec is None or spec.loader is None:
    raise ImportError(f"cannot load {sibling}; restore the CFP script bundle")
commit_state = importlib.util.module_from_spec(spec)
spec.loader.exec_module(commit_state)

state_lock = commit_state.state_lock
_atomic_write_json = commit_state._atomic_write_json


def stamp(state):
    """Migrate edition records in-place and return total and migrated counts."""
    total = 0
    stamped = 0
    for slug, entry in state.items():
        if slug.startswith("_") or not isinstance(entry, dict):
            continue
        total += 1
        if commit_state.cfp_lifecycle.migrate(entry):
            stamped += 1
    return total, stamped


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Stamp schema_version on every cfp-state record (owner migration)."
    )
    parser.add_argument("--state", type=Path, default=commit_state.DEFAULT_STATE_PATH)
    args = parser.parse_args(argv)

    try:
        with state_lock.locked(args.state):
            try:
                state = json.loads(args.state.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                sys.stderr.write(
                    f"stamp-schema-version: cannot read {args.state}: {type(exc).__name__}: {exc}\n"
                )
                return 1
            if not isinstance(state, dict):
                sys.stderr.write(
                    f"stamp-schema-version: {args.state} root is "
                    f"{type(state).__name__}, expected a JSON object\n"
                )
                return 1

            total, stamped = stamp(state)
            if stamped:
                try:
                    _atomic_write_json(args.state, state)
                except OSError as exc:
                    sys.stderr.write(
                        f"stamp-schema-version: cannot write {args.state}: "
                        f"{type(exc).__name__}: {exc}\n"
                    )
                    return 1
            payload = {"total": total, "stamped": stamped}
    except (ValueError, state_lock.LockError) as exc:
        sys.stderr.write(f"stamp-schema-version: {exc}\n")
        return 1

    # Print after releasing the lock — a blocked stdout consumer must not
    # extend the exclusive hold beyond the read-modify-write.
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
