# CFP relevance cache

The check-cfps skill owns `/workspace/group/state/cfp-relevance.sqlite3`.
Only `scripts/relevance-gate.py` reads, writes and replaces cache records.
The `--cache` option overrides the path.

The SQLite `scores` table stores one record per edition slug.

| Field | Format |
|---|---|
| `slug` | Text primary key from the Tier 3 input |
| `schema_version` | Integer, currently 1 |
| `cache_key` | SHA-256 hex digest of the canonical JSON inputs |
| `expires_at` | Unix time in seconds |
| `result` | JSON object in the gate's normal successful result format, including the website evidence used in the judgment |

The key covers the current candidate evidence, submission link, edition date,
deadline, speaker profile, relevance criteria, exact Jev questions, pinned model
version, and routing thresholds. It stores only a digest of the profile and criteria.
The gate checks local exclusions and compares current inputs before using a record.
A hit reuses the website preview for up to seven days from scoring, so edits at the
same URL may take that long to appear in a judgment. Hits do not extend expiry.
A miss fetches a new preview and asks Jev. Jev failures and failed website previews
are ineligible for storage. A bounded preview of a large HTML page is eligible when it contains text.

Each batch drops expired records. The owner replaces a stale or older-format
record after a successful evaluation and leaves newer versions intact until
expiry. Missing, unreadable, expired, or version-mismatched entries take the
normal scoring path. Writes use SQLite transactions. CFP verification and
`cfp-state.json` have their own reader and writer contracts.
