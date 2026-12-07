---
name: check-cfps
description: Finds open CFPs relevant to Baruch across Java/AI/developer conferences and maintains persistent CFP state (sent/dismissed/remind) in cfp-state.json. Use when Baruch asks about upcoming conferences, call for papers, speaking opportunities, CFP deadlines, checking a public Sessionize CFP lead, where to submit a talk proposal, or asks to submit to a named conference.
---

# Check CFPs (with State Management)

Process steps in order. Do not skip ahead.

Fetches open CFPs from multiple sources via `scripts/check-cfps-fetch.py`, applies routing + AI-based relevance analysis in Step 6, and maintains persistent state across sessions. The fetcher owns source-list and blocklist filtering; tier-based routing (including the javaconferences.org auto-approve path) is the agent's work in Step 6.

## Step 1 — Select the CFP workflow

For an explicit interactive submission request to a named conference, read the submission row in the reference below, follow it, and finish here. Do not run discovery for this request.

```text
references/state-management.md
```

For discovery, read and follow `references/discovery-workflow.md` in full.
Pass through the original invocation mode and arguments. Finish here.

## State Management

See `references/state-management.md` for status values, slug format, user-feedback action table, calibration rules, and state-format example. Schema: `/workspace/group/cfp-state.json`; criteria: `/workspace/group/RELEVANCE-CRITERIA.md`.
