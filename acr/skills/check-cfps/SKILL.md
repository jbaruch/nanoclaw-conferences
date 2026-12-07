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
[tracking helper](scripts/track-cfps.py) with the JSON array on stdin:
`python3 <skill-directory>/scripts/track-cfps.py --state <caller-path>`.
Do not use the Tessl state file or any account data.

Each observation has exactly `event` (include edition), `official_url`,
`status` (`open` or `closed`), `deadline`, `timezone`, and `verified_on`
(the date of the live check, YYYY-MM-DD). Use JSON null for an unstated
deadline or time zone. Send only live-confirmed observations from Step 2.

Tracking distinguishes editions even when they reuse an official URL. For
updates, keep the same edition-qualified event name and official URL. The
tracker ignores event-name case and whitespace differences, URL host case,
and URL fragments when matching.

Do not write unverified leads, infer closure from disappearance, or delete
old rows. For a confirmed closure, use the same event and official URL as
the tracked entry when that pairing can be verified. On write failure,
report it and continue to Step 4. A successful write reports written and skipped-older
counts. A lookup-only run never touches local state.

## Step 4 — Report Results

List confirmed open CFPs by relevance, then by deadline. Include the event,
official link, deadline, time zone, and a short reason it matches. Say when the
deadline or time zone is not stated. Put unknown deadlines after known ones
among equally relevant leads. Separate closed and unverified leads and explain
any gaps in evidence. If nothing could be confirmed, say so without implying
that no open CFPs exist. Include the tracking outcome when requested.
