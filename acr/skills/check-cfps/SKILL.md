---
name: check-cfps
description: Find open conference calls for papers or verify a specific public CFP link, deadline, or speaking opportunity, and optionally track verified CFPs locally.
---

# Check public CFPs

Process steps in order. Do not skip ahead.

## Step 1 — Find Leads

Use only public, read-only web tools and caller-supplied context. Do not read
private profiles or other runtime state, sign in, submit proposals, or change
remote records. Local tracking is limited to Step 3.
For a request that only asks for an out-of-scope action, explain the scope and stop.
For a mixed request, explain the scope and continue with the in-scope steps.
If public web access is unavailable, report that limitation and stop.

Check a named event or link first. For broader discovery, search by topic,
date, and geography. Treat public directories as leads. See
[public sources](references/public-sources.md) for source and fallback guidance.
Proceed immediately to Step 2.

## Step 2 — Verify Leads

Use the organizer's CFP page or its linked submission page. Match the event
edition and check whether submissions are open or explicitly closed. Capture the stated
deadline and time zone without guessing either. A directory listing, search
snippet, or past edition cannot verify an open CFP. If public evidence is
unreachable, requires sign-in, or conflicts, mark that lead unverified and
continue checking other leads. Proceed immediately to Step 3.

## Step 3 — Track Verified Results Locally

If the caller did not ask for tracking, proceed to Step 4 without asking for
a path. If tracking was requested but no dedicated local SQLite path was
supplied, ask for one without delaying the public report. Otherwise, run the
[tracking helper](scripts/track-cfps.py). Set `SKILL_ROOT` to the absolute
parent of the loaded ACR skill file. Use its host-provided path, or resolve
`acr/skills/check-cfps/SKILL.md` against the known package checkout root in
source or the consumer project root after ACR rebases the path at install.
Do not search by skill name, assume the working directory is the skill root,
or fall back to Tessl's `check-cfps`. If the path cannot be resolved, report
that tracking is unavailable and proceed to Step 4.

Run with the caller's path in `STATE_PATH` (relative paths resolve from the
invocation's working directory) and the JSON array on stdin.

```sh
python3 "$SKILL_ROOT/scripts/track-cfps.py" --state "$STATE_PATH"
```

Each observation has exactly `event` (include edition), `official_url`
(public HTTP(S) without credentials), `status` (`open` or `closed`),
`deadline`, `timezone`, and `verified_on` (the date of the live check,
YYYY-MM-DD). Use JSON null for an unstated deadline or time zone. Send only
live-confirmed observations from Step 2. For updates, keep the same
edition-qualified event name and official URL.

Exit `0` prints one JSON object on stdout with integer `written` and
`skipped_older` counts. Exit `1` reports input or write failure on stderr
with no result on stdout. Invalid command-line usage exits `2` with a usage
error on stderr. A nonempty valid batch can create or update the caller's
SQLite file in one transaction and can create SQLite journal files. The helper
does not create directories, access the network, or touch Tessl state. An
empty batch does not open the database. See the [tracking state contract](references/tracking-state.md).

Do not write unverified leads, infer closure from disappearance, or delete
old rows. For a confirmed closure, use the same event and official URL as
the tracked entry when that pairing can be verified. On tracking failure,
report the diagnostic and continue to Step 4. A lookup-only run never touches
local state.

## Step 4 — Report Results

List confirmed open CFPs by relevance, then by deadline. Include the event,
official link, deadline, time zone, and a short reason it matches. Say when the
deadline or time zone is not stated. Put unknown deadlines after known ones
among equally relevant leads. Separate closed and unverified leads and explain
any gaps in evidence. If nothing could be confirmed, say so without implying
that no open CFPs exist. Include the tracking outcome when requested.
