# Tier 3 relevance gate

After the geo gate and Tiers 1–2, pipe the remaining candidate objects to:

```bash
TYPESAFE_API_KEY=onecli-managed python3 /home/node/.claude/skills/tessl__check-cfps/scripts/relevance-gate.py
```

Each object needs `slug`. Include available `name`, `description`, `tags`,
`city`, `country`, `is_online`, `website`, `cfp_url`, `organizer`,
`is_user_group`, `source`, `status`, `bot_notes`, and `user_actioned`.
Attach verified Step 5 metadata and any `cfp_tracks`, `audience`, and
`delivery_format` observed for this edition in memory. Each of the three
fields accepts a string or a list of strings. The helper reads the speaker profile from
`/workspace/trusted/user_professional.md` and the operator's criteria from
`/workspace/group/RELEVANCE-CRITERIA.md`.

Use each parallel result's `slug`, `verdict`, and `reason` as Step 6 directs.
For a model case, pass its `evidence` and `evidence_status` to Sonnet 5.5
or newer. Missing and truncated fields are reported by name. Jev requests
enable long context and carry the full collected evidence. A request that
exceeds the total serialized byte budget routes to Sonnet. The gate records
page warnings in `evidence_status` and summarizes them in `metadata_warning`.
Use the returned verdict for unavailable, ambiguous or incomplete results.

The gate considers supplied edition metadata, event-site text
(`website_description`), and text from a distinct CFP page (`cfp_text`).
A shared event and CFP preview appears under `website_description`.
`fit` is the suitability probability.

The initial evaluation is recorded in `skills/check-cfps/references/jev-calibration.md`.

The command supplies a non-secret OneCLI placeholder through the environment;
the gateway injects the vaulted key. Outside NanoClaw, supply the real key
through the process environment. Do not put it in the host project `.env`.
See the docstrings and constants in `relevance-gate.py`,
`relevance_evidence.py`, `website_meta.py` and `relevance_shadow.py` for
routing, evidence budgets, retrieval limits and shadow timing.

Scores and metadata stay in the run artifact. Persist only the existing
`status` and `bot_notes` fields. The CFP record schema remains version 1;
the morning brief continues consuming that schema. The helper preserves
user actions and geo-dismissed rows without network requests. It never
changes Tier 1 approval or Tier 2 blocking.

Before changing the pinned model, questions or routing thresholds, rerun
the helper on candidates from the operator's labelled cohort. Retain the
result artifact with the evaluated model and metadata projection. Summarize
it through the co-shipped evaluator:

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/summarize-calibration.py
```

Supply a stdin JSON object with `labels` (the labelling artifact's `items`
array) and `scores` (the gate's result array), joined by `slug`. The JSON summary
reports the evaluated and excluded cohort, automatic errors, model fallbacks,
preserved rows and missing metadata. Exit 0 emits a JSON summary; exit 2 means
invalid or incomplete inputs, with a diagnostic on stderr and no summary.
Its complete input/output contract is in
`skills/check-cfps/scripts/summarize-calibration.py`. Record the summary with
the run artifact. A small calibration set does not establish accuracy on
future conferences.

## Dry-run question replay

The live gate uses the existing questions from
[the Tier 3 decision](https://github.com/jbaruch/nanoclaw-conferences/issues/91#issuecomment-6215894169).
The revised Choice questions in `relevance_questions.py` are for evaluation.
Before deployment, obtain approval for the question and mapping and replay
recorded real cases under Jev's
[Standing Approval](https://github.com/jbaruch/coding-policy/blob/v0.10.91/skills/jev/references/question-quality.md#standing-approval)
and [Replay and Audit](https://github.com/jbaruch/coding-policy/blob/v0.10.91/skills/jev/references/question-quality.md#replay-and-audit)
requirements.
Record paired raw `answers` objects using the same pinned model and frozen
page previews. Include false suppressions, incomplete metadata and service
errors. In the evaluation environment, run `replay-relevance.py --collect
frozen-cases.jsonl` with `TYPESAFE_API_KEY` in the environment. Each input row
contains `slug`, the frozen classifier `state`, and any routing flags listed
below. Collection uses the same long-context header and request budget as the
live gate and writes paired answers to stdout. Unavailable responses are
recorded as null with a diagnostic on stderr.

Write one JSONL object per case with `slug`, `old_answers` and
`new_answers`. Record an unavailable response as JSON null. Set
`shadow_active` to true to compare the effective routes during the shadow
window. Set `evidence_truncated` to true when the shared packet has any
fields listed in `evidence_status.truncated`. Set `page_unavailable` to true
when a fetch for a supplied website or CFP URL produced a metadata warning.
All flags default to false.

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/replay-relevance.py recorded-cases.jsonl
```

The script reads only the recorded pairs. It emits one JSON object per case
with each version's route, winning options and per-question confidences,
plus `flipped` for a route change. Invalid and unavailable responses yield `model` with null
confidence and a reason. Exit 0 means all rows were read, 1 means the file
could not be read, and 2 means a malformed case envelope. On a malformed
row, output for preceding rows is retained.

## Low speaker-fit shadow

Send rows carrying `shadow` to Sonnet. If the gate prints a shadow-window
diagnostic, add it to the run's policy warnings and follow the returned
verdicts.

After Step 6 Sonnet reviews, run the recorder once before checkpointing the
working set. Pass a stdin JSON object with `scores` (the original gate array)
and `sonnet` (a slug-to-decision map for shadow rows only).
Use `open` or `dismiss` for Sonnet's substantive verdict before write-time
stickiness, and `uncertain` for its explicit abstention. Omit a slug if no
Sonnet verdict was obtained. A resumed run with a saved working set skips
this recording step. Surface a recorder diagnostic in the run's policy
warnings and continue applying Sonnet's decision.

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/relevance_shadow.py record
```

Run the read-only disposition report during or after the window.

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/relevance_shadow.py report
```

The report counts Sonnet's `open`, `dismiss`, `uncertain` and `missing`
dispositions, including repeat reviews of a slug. It marks calibration
confounded because instructions and evidence differ. Interactive Sonnet
can gather additional evidence. See the shadow script docstring for exit codes.

The skill owns `/workspace/group/state/cfp-relevance-shadow-v1/`. Its
`start.json` stores an object with `schema_version: 1` and `started_at`, an
ISO timestamp with timezone. The gate migrates legacy timestamp strings
without resetting the start. It initializes it under a sibling advisory lock. Each atomically published
`batch-*.json` is an array of records with `event`, `schema_version: 1`,
`slug`, `model`, `jev`, and `sonnet`. Only those fields are retained.
Retrying the recorder with the same gate result replaces that batch atomically.
The report reads completed batches. The directory survives CFP checkpoint
cleanup and remains available after the window ends.
