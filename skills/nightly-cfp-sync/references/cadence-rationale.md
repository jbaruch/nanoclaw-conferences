# Cadence rationale

The check-cfps run is heavy — full-cohort Sessionize verification across every stored `open`/`approved` entry, plus the source-feed refresh — so this wrapper runs it in its own bounded container on a capped cadence rather than inline with other maintenance.

## Why a cadence cap

CFP deadlines move on a multi-day horizon, so refreshing `cfp-state.json` periodically rather than daily keeps it current without paying the verification cost every day. The precheck enforces this with a filesystem cursor at `/workspace/group/state/nightly-cfp-sync-cursor.json`. The cap value and the wake/skip predicate are the precheck script's contract (`SKILL.md` names the script, whose `CADENCE` comment is the source for the exact value and the reasoning behind it).

On a due fire the precheck runs the check-cfps discovery entry point. It
hands the read-only results to the existing scheduled workflow in
`/tmp/task-precheck.json`. Nightly discovery caps each HTTP response at 4 MiB
and each child stdout at 1 MiB, discards child stderr, and rejects non-finite
JSON in the handoff. It preserves the per-feed health policy if only one of
the two public feeds fails. Discovery failures and handoffs that exceed the
runner's stdout limit wake the agent with an explicit failure, not to retry
or stamp success. The wrapper reconciles submissions, then a local-only
filter reads the updated CFP state and current travel schedule, then
deduplicates the retained feed rows. Discovery precheck reads neither file.
The agent retains model-based judgment, verification, and the existing state
writers.

## Run ordering vs travel-schedule

check-cfps Step 7 reads `/workspace/group/travel-schedule.json` for its travel-conflict check. When the `nanoclaw-flight-assist` overlay is co-loaded, its travel-sync wrapper refreshes that file on an earlier cron slot, so this wrapper usually sees fresh data. The coupling is loose: check-cfps degrades gracefully when the schedule is stale or a conference's exact dates are unknown, and the wrappers gate independently — no hard ordering dependency exists.
