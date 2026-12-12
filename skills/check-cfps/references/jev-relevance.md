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
or newer. Missing and truncated fields are reported by name. The gate records
page warnings in `evidence_status` and summarizes them in `metadata_warning`.
Service errors, malformed answers, a tied choice and either question's
unsure choice go to Sonnet. The audience unsure option retains the output
key `unknown`.

The gate considers supplied edition metadata, event-site text
(`website_description`), and text from a distinct CFP page (`cfp_text`).
When the CFP URL is the only page or both URLs are identical, its preview
appears once under `website_description`. Each page has a 15-second wall
deadline, at most three redirects, and a 256 KiB HTML read limit. The parser
extracts up to 4,096 normalized characters of descriptions, headings,
paragraphs and list items. The JSON candidate object is capped at 12 KiB,
with up to 4 KiB per value. Text is clipped at a character boundary and
oversized structured values are omitted. The full profile and criteria are
included up to 16 KiB each. These payload limits count JSON bytes after
ASCII escaping.

`fit` is the probability of a suitable in-person submission. The output
also carries `fit_choice`, `fit_probabilities`, and the existing audience
scores. The 0.85 high-fit, 0.35 low-fit and 0.80 audience-mass cutoffs still
apply. A fit-only dismissal requires at least 0.65 explicit poor-fit mass,
the negative mass implied by the original binary threshold. The existing
seven-day window sends those dismissals to Sonnet. A decisive off-topic or
nondeveloper audience can independently trigger a dismissal after both
questions resolve their choices.
Read the helper docstring for the exit and probability contracts.
The initial evaluation is recorded in `skills/check-cfps/references/jev-calibration.md`.

The command supplies a non-secret OneCLI placeholder through the environment;
the gateway injects the vaulted key. Outside NanoClaw, supply the real key
through the process environment. Do not put it in the host project `.env`.
Request and routing contracts live in `skills/check-cfps/scripts/relevance-gate.py`
(docstring, `route` and named constants);
website retrieval bounds live in the `skills/check-cfps/scripts/website_meta.py`
docstring and constants.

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

Before deploying the revised questions, record paired raw `answers` objects
for each labelled edition using the same pinned Jev model. Use the legacy
gate at `a3e44de` for the baseline and the current `build_evidence` and
`ask_jev` functions for the revised question and evidence packet. Freeze site
and CFP previews for collection. Call the classifier functions directly in
the evaluation environment to avoid starting the production shadow window.
Include false suppressions, incomplete metadata and service errors.

Write one JSONL object per case with `slug`, `old_answers` and
`new_answers`. Record an unavailable response as JSON null. Set
`shadow_active` to true to compare the effective routes during the shadow
window. The default is false.

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/replay-relevance.py recorded-cases.jsonl
```

The script reads only the recorded pairs. It emits one JSON object per case
with each version's route, winning options and per-question confidences,
plus `flipped` for a route change. Legacy fit confidence is the larger of
Noul and its complement. Choice confidence is the largest recorded
probability. Invalid and unavailable responses yield `model` with null
confidence and a reason. Exit 0 means all rows were read, 1 means the file
could not be read, and 2 means a malformed case envelope. On a malformed
row, output for preceding rows is retained.

## Seven-day low speaker-fit shadow

The 2026-12-12 owner decision applies to the Jev 1.14 fit and
audience questions. The first nonempty Tier 3 invocation starts a seven-day
UTC interval per group. During that interval, a valid result with fit at or
below 0.35 that would dismiss solely on fit goes to Sonnet and carries
a `shadow` object with event `jev_cfp_low_fit_shadow`, Jev verdict
`dismiss`, pinned model, and a batch ID shared by that invocation.
The 0.80 irrelevant-mass rule still dismisses, including when fit is also
low. Ties and unknown audiences still go to Sonnet through the regular
fallback. At the interval boundary the low-fit route returns to its
pre-shadow behavior. If the window cannot be read or initialized, add
the stderr diagnostic to the run's policy warnings and continue using Sonnet
for low-fit-only cases.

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

Run the read-only agreement report during or after the window.

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/relevance_shadow.py report
```

The report counts review observations, including repeat reviews of a slug.
Agreement is Sonnet dismissals divided by Sonnet opens plus dismissals.
Uncertain and missing reviews have separate counts. With no definitive
reviews, the rate is JSON null. Both commands exit 0 on success, 1 on a
storage error, or 2 on malformed data. They leave CFP state alone.

The skill owns `/workspace/group/state/cfp-relevance-shadow-v1/`. Its
`start.json` stores the UTC start as an ISO timestamp string. The gate
initializes it under a sibling advisory lock. Each atomically published
`batch-*.json` is an array of records with `event`, `schema_version: 1`,
`slug`, `model`, `jev`, and `sonnet`. Only those fields are retained.
Retrying the recorder with the same gate result replaces that batch atomically.
The report reads completed batches. The directory survives CFP checkpoint
cleanup and remains available after the window ends.
