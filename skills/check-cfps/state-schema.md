# CFP state schema

`/workspace/group/cfp-state.json` maps edition slugs to records. Top-level keys
beginning with `_` hold file metadata. The check-cfps skill owns edition records
and their schema. See [state management](references/state-management.md) for
discovery fields and the freshness heartbeat.

## Version 2 fields

| Field | Shape and meaning |
| --- | --- |
| `schema_version` | Integer `2` on each migrated edition. |
| `status` | Existing discovery status. Confirmed submissions use `sent`, including after a decision, delivery or drop. |
| `submitted_talks` | Existing list of submitted talk titles. Legacy lists survive migration. Submission writes project the known titles from the talk records. |
| `lifecycle` | Present when the owner has recorded lifecycle evidence. |
| `lifecycle.revision` | Edition-local integer. Migration starts at `0`. Each changed transition increments it once. Discovery updates and exact replays leave it at the current value. |
| `lifecycle.stage` | Derived edition stage. In precedence order: `dropped` for explicit edition drop, `accepted` when any talk is accepted, `rejected` when at least one talk was submitted and every submitted talk was rejected, `submitted` when submission is known, otherwise `intent`. |
| `lifecycle.intent` | Optional evidence of the owner's explicit submission decision. Discovery approval does not produce this field. |
| `lifecycle.submitted` | Optional evidence of edition submission. A talk submission also establishes edition submission. An empty object records known submission with unspecified date and source. |
| `lifecycle.dropped` | Optional evidence with required `reason`: `not_submitted`, `withdrawn`, or `cancelled`. |
| `lifecycle.talks` | Object keyed by stable talk key. A submission with unknown titles can have an empty object. |
| `talk.title` | Submitted talk title. |
| `talk.submitted` | Submission evidence for that talk. |
| `talk.outcome` | Optional evidence with required `status` (`accepted`, `rejected` or `withdrawn`) and `source`. Absence means unknown. |
| `talk.delivered` | Optional delivery evidence. |

Evidence objects can include `date` (exact `YYYY-MM-DD`) and `source`
(an opaque source identifier). Omit unknown values. The writer uses the
caller's dates and leaves unknown dates absent. For a talk, withdrawal
supersedes acceptance, and acceptance supersedes rejection. An earlier
outcome replay leaves the current outcome in place. Delivery remains recorded
if a later outcome arrives. Record an edition drop explicitly.

```json
{
  "lantern-ridge-2024": {
    "schema_version": 2,
    "status": "sent",
    "user_actioned": true,
    "submitted_talks": ["Maps of the Moss"],
    "lifecycle": {
      "revision": 4,
      "stage": "accepted",
      "intent": {"date": "2024-02-01"},
      "submitted": {},
      "talks": {
        "maps": {
          "title": "Maps of the Moss",
          "submitted": {"date": "2024-02-03"},
          "outcome": {"status": "accepted", "source": "notice-a", "date": "2024-03-01"},
          "delivered": {"date": "2024-05-02"}
        }
      }
    }
  }
}
```

## Record a transition

```sh
python3 scripts/commit-state.py --transition accepted lantern-ridge-2024 \
  --talk maps --source notice-a --date 2024-03-01
```

Use an existing edition slug. The transition kinds are `intent`, `submitted`,
`accepted`, `rejected`, `withdrawn`, `delivered` and `dropped`.
For a new talk submission, supply `--talk KEY --title TITLE`. Use the existing
talk key for further updates. An edition-only `submitted` records a submission
with unknown titles or adds edition-level evidence. Outcomes and delivery
require a submitted talk key. Outcomes require `--source`, and drops require
`--reason`. All transitions accept `--date` and `--source`.

The committer reads fresh state under the shared lock and atomically replaces
the file on change. It prints `{"changed": true, "revision": N}` for a change and
`changed: false` with the current revision for a replay. A replay can supply
missing evidence. Conflicting evidence for the same transition fails with a
diagnostic and leaves the file intact.

## Reader and writer contract

- The check-cfps owner migrates unversioned, version 0 and version 1 records
  via `scripts/stamp-schema-version.py`. Its committer also migrates the
  edition it writes when recording a transition or submission.
- Migration carries forward legacy `sent` records and their titles. Each
  legacy title becomes its talk key. Dates, outcomes, delivery and intent
  stay unknown. Legacy `updated` remains a discovery field.
- Discovery commits preserve the lifecycle on disk. Deduplication retains
  editions with lifecycle evidence or a legacy submission, and leaves
  competing protected editions for manual review.
- Discovery readers use the existing discovery fields and heartbeat.
  Lifecycle readers use version 2 and treat older rows as lacking usable
  lifecycle state until the owner migrates them. Readers treat unsupported
  newer versions as unavailable and leave migration to the owner.
- Readers accepting both versions 1 and 2 must be deployed before the writer
  switches to version 2, including before the first migration or transition.
