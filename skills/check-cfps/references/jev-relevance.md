# Tier 3 relevance gate

After the geo gate and Tiers 1–2, pipe the remaining candidate objects to:

```bash
TYPESAFE_API_KEY=onecli-managed python3 /home/node/.claude/skills/tessl__check-cfps/scripts/relevance-gate.py
```

Each object needs `slug`. Include available `name`, `description`, `tags`,
`city`, `country`, `is_online`, `website`, `cfp_url`, `organizer`,
`is_user_group`, `source`, `status`, `bot_notes`, and `user_actioned`.
Attach Sessionize's verified event metadata from Step 5 in memory; do not
invent descriptions or tags. The helper reads the speaker profile from
`/workspace/trusted/user_professional.md` and the operator's criteria from
`/workspace/group/RELEVANCE-CRITERIA.md`.

Use each parallel result's `slug`, `verdict`, and `reason` as Step 6 directs.
For a model case, pass its `evidence` to Sonnet, including the fetched description.
`metadata_warning` names missing website evidence; it is not evidence that
a conference is irrelevant. A `model` result goes to Sonnet 5.5 or newer.
Service errors, malformed answers and unknown audiences take that route.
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

## Seven-day low speaker-fit shadow

The 2026-12-12 owner decision applies to the existing Jev 1.14 fit and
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
