#!/usr/bin/env python3
"""Lock-owning committer for the check-cfps Step 8 state write.

Step 8 used to have the agent write cfp-state.json directly, which left
the pipeline's main writer outside the advisory-lock discipline the
maintenance scripts follow (state_lock.py) — exactly the lost-update
window the lock exists to close (jbaruch/nanoclaw-conferences#35). This
script is the single committer for the run's working set: the agent
never writes the state file itself.

Input (stdin): a JSON object mapping slug -> record dict — the in-memory
working set after Step 8's priority rules were applied. `_`-prefixed keys
are rejected: config keys (`_blocked_prefixes`) are user-managed and the
freshness heartbeat (`_last_checked`) has its own single writer
(stamp-last-checked.py).

Under the advisory lock it re-reads the on-disk state and applies the
working set as per-slug replacements, so a concurrent writer's updates to
OTHER slugs always survive. One invariant is re-checked at commit time
against the fresh read: a record that is `user_actioned: true` ON DISK is
never overwritten (the agent's copy may predate the user's action) —
those slugs are skipped and counted. Absent state file = first run =
empty state, and that empty state is materialized on disk under the same
lock even when the working set writes no record: the Step 8 stampers
that run next (stamp-schema-version.py, stamp-last-checked.py) exit 1 on
a missing file, so a first run whose discovery found nothing has to leave
a readable `{}` behind. An already-present state file with nothing to
write is left untouched.

Output (stdout, JSON): {"written": N, "skipped_user_actioned": M,
"total_records": T} — T is the record count in the file after commit.
Optional --expected-digests FILE adds source-snapshot guards. The JSON file
maps every working-set slug to record_digest(original_record), using None
for an absent record. Under the same write lock, changed source records are
skipped and reported in skipped_changed; operator actions still win. The
legacy output shape stays unchanged when this option is absent.
--submission-confirmed lets a confirmation mail overwrite an operator decision:
the mail proves the submission happened after that decision.
With --submission-confirmed, --report-committed adds a "committed" array to
stdout. Each {"edition": slug, "revision": N} identifies a lifecycle revision
advanced by this successful commit. A run with no advances returns [].
--snapshot instead reads a slug -> original record (or null for absence)
JSON object from stdin and emits its fingerprint mapping without opening the
state file. It is mutually exclusive with --expected-digests. Complete guarded
writes with the owner's stamp-schema-version.py; snapshot mode has no writes.

--transition KIND EDITION records lifecycle evidence for an existing edition
and prints its revision and whether the state changed. See state-schema.md
for transition arguments and replay rules.

Exit 0 on success; exit 1 with a stderr diagnostic on malformed stdin,
`_`-prefixed or non-dict payload entries, unreadable state, write
failure, or lock failure.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
from pathlib import Path


def _load_sibling(name):
    sibling = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, sibling)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {sibling}; restore the CFP script bundle")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


state_lock = _load_sibling("state_lock")
cfp_lifecycle = _load_sibling("cfp_lifecycle")

DEFAULT_STATE_PATH = Path("/workspace/group/cfp-state.json")


def _atomic_write_json(path, payload):
    """Sync a temporary JSON file, replace `path`, then sync its parent directory.

    Preserve the existing file's mode (0644 fallback). Raises on failure;
    cleanup uses try/finally (no broad except) per
    `coding-policy: error-handling`."""
    try:
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        mode = 0o644
    tmp = tempfile.NamedTemporaryFile(
        mode="w",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
        encoding="utf-8",
    )
    replaced = False
    try:
        json.dump(payload, tmp, indent=2, ensure_ascii=False)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        os.chmod(tmp.name, mode)
        os.replace(tmp.name, path)
        replaced = True
        parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        if not replaced:
            if not tmp.closed:
                tmp.close()
            try:
                os.unlink(tmp.name)
            except FileNotFoundError:
                pass


def record_digest(record: object) -> str:
    """Canonical source fingerprint shared by snapshot producers and this writer."""
    raw = json.dumps(
        record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _preserve_lifecycle(on_disk, proposed, confirmed):
    current = on_disk if isinstance(on_disk, dict) else {}
    record = {
        key: value for key, value in proposed.items() if key not in ("schema_version", "lifecycle")
    }
    if "schema_version" in current:
        record["schema_version"] = current["schema_version"]
    if "lifecycle" in current:
        record["lifecycle"] = current["lifecycle"]
    if current.get("status") == "sent":
        for key in ("status", "user_actioned", "submitted_talks"):
            if key in current:
                record[key] = current[key]
    advanced = False
    if proposed.get("status") == "sent":
        if confirmed and current:
            record = {
                **current,
                **{key: proposed[key] for key in ("updated", "user_actioned") if key in proposed},
            }
        # Seed from the on-disk record before applying incoming submission evidence.
        record.pop("submitted_talks", None)
        if current.get("status") == "sent" and "submitted_talks" in current:
            record["submitted_talks"] = current["submitted_talks"]
        if current.get("status") != "sent":
            record["status"] = current.get("status", "open")
        advanced = cfp_lifecycle.merge_legacy_submission(
            record, cfp_lifecycle.submission_titles(proposed)
        )
    return record, advanced


def _commit_transition(args):
    kind, edition = args.transition
    try:
        if kind not in cfp_lifecycle.TRANSITIONS or not edition.strip() or edition.startswith("_"):
            raise ValueError("supply a supported transition and an edition slug")
        with state_lock.locked(args.state):
            state = json.loads(args.state.read_text(encoding="utf-8"))
            record = state.get(edition) if isinstance(state, dict) else None
            if not isinstance(record, dict):
                raise ValueError("supply the slug of an existing edition record")
            changed = cfp_lifecycle.record_transition(
                record,
                kind,
                talk_key=args.talk,
                title=args.title,
                source=args.source,
                day=args.date,
                reason=args.reason,
            )
            if changed:
                _atomic_write_json(args.state, state)
            result = {"changed": changed, "revision": record["lifecycle"]["revision"]}
    except (OSError, ValueError, state_lock.LockError) as exc:
        sys.stderr.write(f"commit-state: cannot record transition: {exc}\n")
        return 1
    print(json.dumps(result))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Commit the Step 8 working set to cfp-state.json under the advisory lock."
    )
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument(
        "--submission-confirmed",
        action="store_true",
        help="A confirmation mail proves the submission, so it outranks an earlier decision",
    )
    parser.add_argument(
        "--report-committed",
        action="store_true",
        help="Include committed lifecycle revisions in submission-confirmed output",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--expected-digests", type=Path, help="JSON source fingerprints for every proposed slug"
    )
    mode.add_argument(
        "--snapshot",
        action="store_true",
        help="Emit source fingerprints from stdin; no state access",
    )
    mode.add_argument("--transition", nargs=2, metavar=("KIND", "EDITION"))
    parser.add_argument("--talk")
    parser.add_argument("--title")
    parser.add_argument("--source")
    parser.add_argument("--date")
    parser.add_argument("--reason", choices=cfp_lifecycle.DROP_REASONS)
    args = parser.parse_args(argv)
    if args.report_committed and (not args.submission_confirmed or args.snapshot):
        parser.error("--report-committed requires a --submission-confirmed write")
    if args.transition:
        if args.submission_confirmed:
            parser.error("--submission-confirmed is for working-set commits")
        return _commit_transition(args)
    if any(
        value is not None for value in (args.talk, args.title, args.source, args.date, args.reason)
    ):
        parser.error("transition options require --transition")

    raw = sys.stdin.read()
    try:
        working_set = json.loads(raw)
    except json.JSONDecodeError as exc:
        sys.stderr.write(f"commit-state: stdin is not valid JSON: {exc}\n")
        return 1
    if not isinstance(working_set, dict):
        sys.stderr.write(
            f"commit-state: stdin root is {type(working_set).__name__}, "
            f"expected a JSON object of slug -> record\n"
        )
        return 1
    for slug, record in working_set.items():
        if slug.startswith("_"):
            sys.stderr.write(
                f"commit-state: refusing to write config/heartbeat key {slug!r} — "
                f"`_`-prefixed keys have their own writers (stamp-last-checked.py, "
                f"user-managed config); remove it from the payload and rerun\n"
            )
            return 1

        if not isinstance(record, dict) and not (args.snapshot and record is None):
            sys.stderr.write(
                f"commit-state: record for {slug!r} is {type(record).__name__}, "
                f"expected an object — fix the working set and rerun\n"
            )
            return 1

    if args.snapshot:
        try:
            snapshot = {slug: record_digest(record) for slug, record in working_set.items()}
        except (ValueError, UnicodeEncodeError) as exc:
            sys.stderr.write(
                f"commit-state: cannot fingerprint source snapshot: {exc}; "
                "restore finite UTF-8 records before retrying\n"
            )
            return 1
        print(json.dumps(snapshot))
        return 0

    expected = None
    if args.expected_digests is not None:
        try:
            expected = json.loads(args.expected_digests.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            sys.stderr.write(
                f"commit-state: cannot read source fingerprints: {exc}; "
                "restore the snapshot before retrying\n"
            )
            return 1
        if (
            not isinstance(expected, dict)
            or set(expected) != set(working_set)
            or any(
                not isinstance(value, str) or re.fullmatch(r"[a-f0-9]{64}", value) is None
                for value in expected.values()
            )
        ):
            sys.stderr.write(
                "commit-state: supply one valid source fingerprint per proposed slug "
                "before retrying\n"
            )
            return 1

    try:
        with state_lock.locked(args.state):
            state_absent = False
            try:
                state = json.loads(args.state.read_text(encoding="utf-8"))
            except FileNotFoundError:
                state = {}
                state_absent = True
            except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                sys.stderr.write(
                    f"commit-state: cannot read {args.state}: "
                    f"{type(exc).__name__}: {exc} — restore or repair the file "
                    f"and rerun\n"
                )
                return 1
            if not isinstance(state, dict):
                sys.stderr.write(
                    f"commit-state: {args.state} root is {type(state).__name__}, "
                    f"expected a JSON object — restore or repair the file and rerun\n"
                )
                return 1

            written = 0
            skipped_user_actioned = 0
            skipped_changed: list[str] = []
            committed: list[dict[str, str | int]] = []
            for slug, record in working_set.items():
                on_disk = state.get(slug)
                for candidate in (on_disk, record):
                    if isinstance(candidate, dict):
                        version = candidate.get("schema_version", 0)
                        if type(version) is int and version > cfp_lifecycle.SCHEMA_VERSION:
                            raise ValueError(
                                f"{slug!r} uses schema version {version}. "
                                "Upgrade the state writer before retrying."
                            )
                # Commit-time re-check against the FRESH read: the agent's
                # copy may predate a user action taken mid-run.
                if (
                    isinstance(on_disk, dict)
                    and on_disk.get("user_actioned") is True
                    and not args.submission_confirmed
                ):
                    skipped_user_actioned += 1
                    continue
                if expected is not None:
                    try:
                        actual = record_digest(on_disk)
                    except (ValueError, UnicodeEncodeError) as exc:
                        sys.stderr.write(
                            f"commit-state: cannot fingerprint stored source: {exc}; "
                            "repair the state before retrying\n"
                        )
                        return 1
                    if actual != expected[slug]:
                        skipped_changed.append(slug)
                        continue
                record, advanced = _preserve_lifecycle(on_disk, record, args.submission_confirmed)
                if args.report_committed and advanced:
                    committed.append({"edition": slug, "revision": record["lifecycle"]["revision"]})
                state[slug] = record
                written += 1

            # `state_absent` carries the first-run case through an empty
            # working set: the file has to exist for the stampers that
            # follow, so materialize `{}` rather than skipping the write.
            # An existing file with nothing written stays untouched.
            if written or state_absent:
                try:
                    _atomic_write_json(args.state, state)
                except OSError as exc:
                    sys.stderr.write(
                        f"commit-state: cannot write {args.state}: {type(exc).__name__}: {exc}\n"
                    )
                    return 1
            total = sum(
                1 for k, v in state.items() if not k.startswith("_") and isinstance(v, dict)
            )
            payload: dict[str, int | list[str] | list[dict[str, str | int]]] = {
                "written": written,
                "skipped_user_actioned": skipped_user_actioned,
                "total_records": total,
            }
    except (ValueError, state_lock.LockError) as exc:
        sys.stderr.write(f"commit-state: {exc}\n")
        return 1

    if expected is not None:
        payload["skipped_changed"] = skipped_changed
    if args.report_committed:
        payload["committed"] = committed

    # Print after releasing the lock — a blocked stdout consumer must not
    # extend the exclusive hold beyond the read-modify-write.
    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
