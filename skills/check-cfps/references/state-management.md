# cfp-state.json — State Management

Referenced from the check-cfps skill. See the [CFP state schema](../state-schema.md) for the lifecycle format and reader and writer contract.

## Status values

`open`, `approved`, `dismissed`, `conflict`, `sent`, `remind`, `expired`. User wording like "submitted to [conf]" normalizes to `status: sent`; `submitted` is not a distinct status.

`expired` has a single writer: `scripts/expire-cfps.py` (check-cfps Step 5 pre-verify), which closes out stale non-Sessionize `open`/`approved` rows past their deadline-of-record (jbaruch/nanoclaw-conferences#27); Sessionize rows are instead dismissed by the live-verify "MISSED" path. Expiry overrides `shown_in_brief` stickiness (same basis as the Step 8 confirmed-closed exception) but never touches `user_actioned: true` rows. Revival: `expired` slugs are not hidden by the fetcher's state filter, so a CFP re-listed upstream with an extended deadline re-enters as a candidate and is rewritten from the fresh verdict.

## Slug format

`{conference-name-slug}-{year}` — lowercase, spaces/punctuation to hyphens.

## User feedback actions

Discovery decisions set `user_actioned: true`. The lifecycle command sets it when it records submission. Offering submission choices leaves state untouched.

| User input | Action |
|-----------|-------|
| «подавай на [conf]» / "submit to [conf]" | Record explicit intent through the transition command, then follow the proposal-selection flow below. |
| "sent to [conf]" / "submitted to [conf]" | Record a submitted transition for each known talk. Use the edition alone when titles are unknown. |
| "not interested [conf]" / "skip [conf]" | `status: dismissed`, `user_actioned: true` |
| "remind me [N] days before deadline [conf]" | `status: remind`, `remind_before_days: N`, `user_actioned: true` |
| "remind me about [conf] in a week" | `status: remind`, `remind_before_days: 7`, `user_actioned: true` |
| "show again [conf]" | Clear the discovery decision. Retain edition records that contain lifecycle evidence. |

### Select talks for this CFP

1. Read the current CFP page, FAQ, or Sessionize event for its per-speaker proposal limit and tracks. Tell Baruch the verified limit, or say no limit is stated on the pages you could read. If the CFP could not be read, say so and stop before submission.
2. Match the current-season talk catalog against this CFP's tracks. Offer each fitting proposal up to the cap in an `owner.answer.v1` card, with «Все подходящие» as the default for the offered set. Never reuse the last conference's set. If none fit, tell Baruch and stop.
3. Use the owner's configured personal public-activity submission account from the private profile for both sign-in and the form contact email. For Google Forms, verify that the signed-in account shown in the form header matches that account, even if the contact field is correct. In the `owner.answer.v1` card, explicitly list the sign-in account and form contact email as separate entries, even when they are identical. If either identity is wrong, missing, or cannot be verified, tell the owner and stop before submission. Use the private profile for the actual email addresses and company/title values. Keep company/title and work logistics routing unchanged. Submit only after Baruch selects. Add Leonid as co-speaker when submitting “The Case of the Missing Bottleneck”. Record confirmed submissions using the sent action above.

## Calibration

Record Baruch's dismissal reason in `baruch_notes`. When a deadline expires with `status: "open"`, ask if he submitted and record the outcome. When Baruch restores a bot-dismissed CFP, note it in `baruch_notes` for future calibration.

## Priority interests

`matched_interests` is an orthogonal axis to `status` (jbaruch/nanoclaw-admin#308). Step 6 judges each `open`/`approved` CFP against the operator-owned priority list and records the matched interest `id`s. The morning brief partitions on this field: a non-empty list OR an absent field → pinned brief; an explicit empty list `[]` → separate non-pinned follow-up. The absent-vs-empty distinction is load-bearing — never normalise absent to `[]`.

Priorities live at `/workspace/group/cfp-priorities.json` — operator-owned, same provenance as `RELEVANCE-CRITERIA.md`, NOT shipped in the plugin. The interest taxonomy is data, not code: edit this file to change what's priority (drop Java, add Rust) with no skill or schema change. Each interest carries `id`, `label`, `keywords`, `sources`, and an optional free-text `note`. Shape:

```json
{
  "priority_interests": [
    { "id": "ai",   "label": "AI",   "keywords": ["AI", "ML", "LLM", "agent", "GenAI"], "sources": [] },
    { "id": "java", "label": "Java", "keywords": ["Java", "JVM", "Kotlin", "Spring"], "sources": ["javaconferences.org"] },
    { "id": "agentcon", "label": "AgentCon (first-world only)", "keywords": ["AgentCon"], "sources": [],
      "note": "Priority only when held in a first-world country (US, Canada, EU/EEA + UK, developed Asia). Elsewhere is NOT priority." }
  ]
}
```

`keywords` and `sources` are hints for the Step 6 judgment, not literal match gates. The optional `note` is authoritative operator intent the judgment honors — use it for rules `keywords`/`sources` can't express (geo scoping, source-scoped topic filters); a `note` constraint can EXCLUDE an otherwise-matching keyword/source hit. Missing or empty file ⇒ Step 6 tags nothing AND clears `matched_interests` from the non-`user_actioned` entries it processes ⇒ the brief pins everything (no policy, no split). The clear matters: an entry that earned `[]` under a prior config would otherwise stay demoted after the config is removed.

Tagging is two-stage (jbaruch/nanoclaw-admin#308): the deterministic prefilter `scripts/match-priorities.py` consumes CFP records and emits each one's `proposed_interests`; Step 6's LLM then arbitrates — REMOVE what a `note` excludes or the description contradicts, ADD content-only matches with no proposal (e.g. "Confitura" → `java`). The prefilter never applies `note` exclusions or no-hit additions; those are judgment. The matching predicates are the script's contract — see the `match-priorities.py` top-of-file docstring.

## Lifecycle writes

The check-cfps skill owns migration and lifecycle writes. Step 8 invokes
`scripts/stamp-schema-version.py` to migrate the file, including prior submissions.
Discovery writes preserve the current lifecycle fields under the shared state lock.

Use `scripts/commit-state.py --transition` with the edition slug and, for talk-level
transitions, its stable talk key. Supply the evidence date when known. Automated
relevance approval only changes discovery status. Submission confirmations still
flow through the same committer and keep `status: sent` and `submitted_talks`
available for existing readers.

## Freshness heartbeat — `_last_checked`

Top-level `_`-prefixed config field (not a CFP record). The UTC ISO-8601 instant the check-cfps pipeline last ran to completion, **independent of whether any record changed** — a run that re-verified everything and changed nothing still advances it. It answers "did the pipeline run?", which per-record `updated`/`last_verified` cannot: those stay put when nothing changed, so a healthy idle pipeline looks identical to a dead one if you read them alone.

- **Single writer:** `check-cfps` Step 8, via `scripts/stamp-last-checked.py` — the sole writer, run on every successful pipeline pass. Not LLM hand-written.
- **Distinct from the wrapper cursor:** `nightly-cfp-sync-cursor.json` `last_run` records when the *wrapper* last fired (gates cadence); `_last_checked` records when *check-cfps itself* last ran, including direct (non-wrapper) invocations. Both exist on purpose.
- A frozen `_last_checked` (older than the longest expected gap between runs) means the pipeline genuinely stopped running — a real alert.

See the [CFP state schema](../state-schema.md) for an edition example.
