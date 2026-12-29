---
name: nightly-cfp-sync
description: "Runs the scheduled CFP refresh via check-cfps, verifies Sessionize entries, updates cfp-state.json, reports exceptions, and stamps the success cursor for the silent-run watchdog. Use for the nightly schedule, 'cfp sync', 'sync cfps', 'nightly cfp sync', 'refresh cfps nightly', or 'run the scheduled CFP refresh'. For interactive CFP discovery use check-cfps."
cadence: "30 6 * * * (TZ=local)"
# agentModel pin renewal (no scanner tracks model pins): revisit when a newer
# Sonnet tier ships (e.g. Sonnet 5); before bumping, revalidate with a one-shot
# check-cfps run and confirm verify-sessionize.py fires end-to-end (see #50).
agentModel: "claude-sonnet-5-5"
script: "scripts/precheck-nightly-cfp-sync.py"
evidence: "cfp-state.json#_last_checked"
---

# Nightly CFP Sync

Process steps in order. Do not skip ahead.

Use the directory containing the loaded `SKILL.md` to resolve the commands here and in its references. Set `SKILL_MOUNT` to the absolute parent directory of that skill directory, a trailing slash, and the active skill prefix (`acr__jbaruch__nanoclaw-conferences__` for ACR, `tessl__` for Tessl, or empty in a source checkout). Report a missing co-installed target.

For each typed Skill call, substitute the registered name for the indicated skill from its provider: `check-cfps` from `jbaruch/nanoclaw-conferences`. Use the name listed by the running agent. Report an unavailable skill.

Keep the CFP list private. Send only the notices specified below. The precheck in `scripts/precheck-nightly-cfp-sync.py` controls cadence (`references/cadence-rationale.md`).

## Step 1 — Refresh CFP data

Before anything else, capture the run-start instant once and hold it for Step 2's cursor gate:

```bash
date -u +%Y-%m-%dT%H:%M:%SZ
```

Then mark what the owner already submitted, so the brief stops listing it:

```bash
python3 "${SKILL_MOUNT}nightly-cfp-sync/scripts/mark-submitted.py"
```

The script's docstring owns its output. On failure, send one sanitized diagnostic and ask the operator to fix the indicated mailbox or CFP state problem. On success, report unmatched senders only when present. Count either notice as `surfaced` for Step 3. Proceed immediately to the scheduled call.

`Skill(skill: "<registered check-cfps name>", args: "scheduled")` — refresh open CFP data, apply Sessionize verification, update `cfp-state.json` using the inner skill's scheduled mode.

Keep scheduled mode active through the entire inner invocation, including resume and fallback paths. Do not add web research before or after it. Complete Step 2's cursor write in this invocation; never defer it to a later turn.

Keep the list private. Pass only Step 8’s JSON or the feed abort as data. Replace the placeholder below with that JSON verbatim. Read `verdict` and `notices` from stdout JSON.

```bash
python3 "${SKILL_MOUNT}nightly-cfp-sync/scripts/check-report.py" <<'CFP_REPORT'
<report JSON>
CFP_REPORT
```

On invocation failure, required tool denial, missing or unusable output, validator error or verdict `failed`, use `mcp__nanoclaw__send_message` to tell Baruch the sanitized cause and how to retry the scheduled sync. Keep the cursor, emit `<internal>nightly-cfp-sync exited: inner-skill-fail</internal>` and stop here.

Send one short message per key in `notices` via `mcp__nanoclaw__send_message`. Each selects `surfaced` in Step 3:

- `source_warnings` — name affected feeds and statuses even on empty runs.
- `existing_verify_failed` — give the stale count and next-cycle retry.
- `research_warnings` — name CFPs missing topic evidence. New uncertain candidates stayed unsaved and existing decisions stand.
- `policy_warnings` — report unavailable policy files and omitted filters or a skipped travel check. Ask the operator to restore the named file. Sanitize diagnostics.
- `ambiguous_urls` — list URLs with their edition slugs for manual review. Schema stamping excluded those editions.

If notice delivery fails, keep the cursor, report the delivery error with a request to check messaging access and finish with the inner-skill failure marker above. On verdict `ready`, proceed immediately to Step 2 after sending any notices. On `skipped`, notify Baruch via `mcp__nanoclaw__send_message` that verification will retry next cycle. Keep the cursor, emit `<internal>nightly-cfp-sync exited: verify-skipped</internal>` and finish here.

## Step 2 — Advance the success cursor

Reachable only if Step 1 completed without a technical failure. Run the stamp script silently — its JSON stdout is internal bookkeeping; do NOT echo it or narrate "cursor stamped" / "run complete" to chat.

```bash
python3 "${SKILL_MOUNT}nightly-cfp-sync/scripts/stamp-cursor.py" --since "<run-start captured in Step 1>"
```

The script checks this run's verification heartbeat before updating the cursor. See `scripts/stamp-cursor.py` for the gate and output schema.

Handle the exit code:

- **Exit 0** — cursor advanced. Stdout `{"status": "stamped", "last_run": "<iso>", "cursor_path": "<path>"}`. Proceed to Step 3.
- **Exit 3** — verification not evidenced on the heartbeat this run (driver skipped or Sessionize unreachable); the cursor did NOT advance, by design, so the next cadence fire retries sooner. Stdout `{"status": "skipped", "verification": "unevidenced", "reason": "<why>", "cursor_path": "<path>"}`. If Step 1 did not already send the heartbeat-held notice, send it via `mcp__nanoclaw__send_message`. Emit `<internal>nightly-cfp-sync exited: verify-skipped</internal>` as your final turn text and finish here.
- **Exit 2** — cursor write failure (diagnostic on stderr); the cursor did NOT advance. Do NOT emit the healthy Step 3 marker, which would falsely tell the silent-success watchdog the run completed. Emit `<internal>nightly-cfp-sync exited: cursor-stamp-fail</internal>` as your final turn text and finish here. The next cadence fire retries.

## Step 3 — Observable-silence marker

Your entire final turn is EXACTLY the one `<internal>` line below — no preceding prose, status report, or narration of Steps 1-2 (any Step 1 notices were already sent separately). This is the marker the silent-success watchdog reads from `task_run_logs.result` to tell healthy quiet from broken-silently runs: `<internal>nightly-cfp-sync ran <slot_key>: clean</internal>` when Step 1 forwarded no notice, or `<internal>nightly-cfp-sync ran <slot_key>: surfaced</internal>` when it did. `<slot_key>` is today's UTC date in `YYYY-MM-DD` form. Finish here.
