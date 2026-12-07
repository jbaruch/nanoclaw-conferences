# Cadence rationale

The check-cfps run is heavy — full-cohort Sessionize verification across every stored `open`/`approved` entry, plus the source-feed refresh — so this wrapper runs it in its own bounded container on a capped cadence rather than inline with other maintenance.

## Why a cadence cap

CFP deadlines move on a multi-day horizon, so refreshing `cfp-state.json` periodically rather than daily keeps it current without paying the verification cost every day. The precheck enforces this with a filesystem cursor at `/workspace/group/state/nightly-cfp-sync-cursor.json`. See `skills/check-cfps/scripts/precheck-nightly-cfp-sync.py` and its `CADENCE` constant for the wake/skip contract.

The existing cadence entry point delegates to the precheck shipped alongside
`check-cfps`. On a due fire the precheck hands read-only discovery results
to the scheduled owner workflow in `/tmp/task-precheck.json`. An oversized,
invalid, or failed discovery returns an explicit failure wake with a safe
diagnostic. The limits are defined in
`skills/check-cfps/scripts/discovery_handoff.py`. A healthy feed remains usable
when the other fails. The owner workflow reconciles submissions before applying
local CFP-state and travel filters. The precheck neither reads those files nor
writes state. Verification and the success cursor remain with the existing
owner workflow. The co-located precheck does not register a second cadence.


## Run ordering vs travel-schedule

check-cfps Step 7 reads `/workspace/group/travel-schedule.json` for its travel-conflict check. When the `nanoclaw-flight-assist` overlay is co-loaded, its travel-sync wrapper refreshes that file on an earlier cron slot, so this wrapper usually sees fresh data. The coupling is loose: check-cfps degrades gracefully when the schedule is stale or a conference's exact dates are unknown, and the wrappers gate independently — no hard ordering dependency exists.
