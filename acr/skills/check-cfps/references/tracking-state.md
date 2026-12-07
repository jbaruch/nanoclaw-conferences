# Public CFP tracking state

The ACR `check-cfps` skill owns the caller-selected SQLite ledger.
`scripts/track-cfps.py` is its sole writer and handles schema changes. No
other reader or writer ships with the skill. This ledger is separate from
Tessl's `cfp-state.json`. The ledger must be an on-disk file. SQLite's
`:memory:` is not a valid state path.

The first released shape is `public_cfp_observations_v1`. Each row stores
integer `schema_version = 1`, text `key`, `event`, `official_url`, `status`
(`open` or `closed`) and `verified_on` (ISO YYYY-MM-DD), and nullable text
`deadline` and `timezone` (SQL NULL when not stated). All other fields are
required. The writer supplies the key and schema version. The key identifies
the edition-qualified event and its official URL, ignoring event-name case and
whitespace differences, URL host case, and URL fragments. A matching row is
replaced only by an observation from the same or a later verification date.

Read-only consumers should use only version 1 rows and treat absent or
unsupported state as no usable prior observation. A stored row is last-seen
evidence, not authority for current status. Reverify against the live official
source. Only the owning helper may migrate a released schema. This first
version does not migrate databases made by unreleased builds. If the version
column is missing or any stored row has a version other than integer 1, the
writer rejects the entire write batch without modifying the ledger. Use a
new path and replay live-verified observations, leaving the old file intact.
