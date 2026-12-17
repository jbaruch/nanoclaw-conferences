# State-write procedure

Required procedure for check-cfps Step 8, in both scheduled and interactive modes. Execute in order; return to Step 8 for the internal report. Paths beginning `references/` are relative to the owner skill directory.

**Pre-write: dedup by URL.** Run the dedup script against on-disk state to collapse any two entries whose `cfp_url` normalises to the same `<host><path>` (lowercase host, scheme/query/fragment dropped, trailing `/` stripped):

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/dedup-by-url.py
```

On a non-zero exit, stop Step 8 before lookup or commit and surface the diagnostic. If a merge group contains a record with a newer schema version, dedup leaves the entire state file untouched. Upgrade the check-cfps plugin before retrying.

Winner selection, source-priority ranking, and merge-field inheritance are the script's contract — see the `scripts/dedup-by-url.py` docstring; do not re-derive them in prose. What the skill relies on: `user_actioned` entries always win and are never mutated, and priority-bearing source attribution plus the `name` survive the merge (jbaruch/nanoclaw-conferences#23/#25). Groups with multiple protected editions are counted in `skipped_multi_user_actioned` and left for manual review. Use the structured lookup report below to surface these groups once per run.

Pass the full in-memory working set as JSON (slug to record), including new candidates from Steps 2–4 and stored rows carried through Steps 5–7:

```bash
printf '%s' '<working-set json>' \
  | python3 /home/node/.claude/skills/tessl__check-cfps/scripts/dedup-by-url.py --lookup-working-set
```

On a non-zero exit, surface the diagnostic and stop before committing. On success, use only the returned `entries` for the proposal write. The helper excludes updates whose incoming URL has multiple matches, including alternate spellings of the same URL. It also excludes updates keyed by any slug in those groups, even when the incoming URL changed. Keep the lookup's `ambiguous_urls` mapping (normalized URL to matching edition slugs) for item 10.

For each remaining entry, `lookup` maps its URL to the existing slug or null. Rewrite the entry's key when a slug is returned and keep its key otherwise. This matters for stored rows too: the dedup pass above may have deleted a stored row's slug as a duplicate, and writing it back under its old key would resurrect the duplicate the dedup just removed (jbaruch/nanoclaw-conferences#24). If the rewrite makes two in-memory entries share a slug, they are both updates to that one state row — apply the priority rules below once for that slug. Continue through the commit and stampers with the schema exclusions in item 11, even if every proposed update was skipped.

Then apply priority rules (earlier wins):

1. **`user_actioned: true`** — preserve the entry's decision + metadata fields untouched: the bot does not refresh `updated`/`last_verified` (rules 5/6 apply only to entries actively written this run, not to preserved `user_actioned` ones) and does not re-tag `matched_interests`. Item 11 governs owner schema migration, including exclusions for ambiguous editions.
2. **Sticky (`shown_in_brief: true`)** — preserve `status` and the relevance notes in `bot_notes`. Allowed updates: `deadline`, `city`, `conf_date`, `updated`, `last_verified`, `stale` + `⚠️ STALE DATA` prefix. The helper in item 9 applies the permitted exact-date warning update to these preserved notes. Exceptions: a Step 5 confirmed closed or online result, a Step 6 geo-gate `excluded` verdict, and a Step 6 Jev `dismiss` verdict override stickiness. The initial Step 6 backfill may also apply an evidenced Sonnet dismissal when the prior notes lack `Jev relevance v1:`; retain the prescribed dismissal prefix. A Jev outage or unresolved model case never overrides stickiness.
3. **Existing `open`/`approved` without sticky** — update status, `bot_notes`, metadata. Downgrade-to-dismissed MUST set `status: "dismissed"`.
4. **New entries** — write status and `bot_notes` from Steps 6–7. Inherit `_verified_this_run: true` from Step 5. New entries that fail Sessionize verification are dropped.
5. Set `updated` to today on every written entry.
6. Set `last_verified` to today for every `_verified_this_run: true` entry.
7. `_verify_failed: true` AND status still `open`/`approved`: persist `stale: true` and prepend the canonical stale prefix per `references/contracts.md` (idempotent). Cleared on next successful verification.
8. Persist `matched_interests` from Step 6 on every `open`/`approved` entry it tagged this run. When Step 6 cleared it (priorities config missing/empty), delete the field from those entries; preserve the prior value untouched on `user_actioned: true` entries.
9. **Commit through the lock-owning writer — never write cfp-state.json directly.** First pass the final working set and exact-date availability judgments to the warning helper after the priority merge above. Use the final deduplicated slugs in both maps. On a resumed write, reassess date availability from the final entries' `conf_date` values.

   ```bash
   python3 /home/node/.claude/skills/tessl__check-cfps/scripts/update-travel-warnings.py
   ```

   Stdin: `{"entries": {"<slug>": <record>}, "exact_dates_known": {"<slug>": <boolean>}}`. Supply the judgments required by the helper's docstring. Stdout is the updated `slug → record` working set, with no judgment fields added; the helper owns warning normalization and preservation guards. Exit 1 is invalid input: surface the diagnostic and abort before commit. This helper writes no files.

   Pipe its successful output (`_`-prefixed keys excluded) to the committer, which applies per-slug replacements under the shared advisory lock (jbaruch/nanoclaw-conferences#35):

   ```bash
   printf '%s' '<working-set json>' | python3 /home/node/.claude/skills/tessl__check-cfps/scripts/commit-state.py
   ```

   Concurrent writers' updates to other slugs survive, and `user_actioned: true` is re-checked on disk at commit time so a mid-run user action is never overwritten — surface a non-zero `skipped_user_actioned` in the run report. Payload validation, the `_`-key refusal, and the output shape are the script's contract (`scripts/commit-state.py` docstring). Abort on non-zero exit.

10. **Post-write dedup guard.** After the state write, re-run `dedup-by-url.py` (same invocation as the pre-write pass). This is the deterministic backstop against duplicate resurrection: if any write re-created a slug the pre-write dedup had merged away, this pass collapses it again before the stampers run (jbaruch/nanoclaw-conferences#24). Groups with multiple protected editions remain for manual review. A clean run reports `slugs_dropped: 0`; a non-zero count means the lookup rewrite above was missed — surface it in the run report.

   Surface the post-write pass's stderr even when it succeeds. On a non-zero exit, stop before stamping. On success, merge the post-write JSON's `ambiguous_urls` into the lookup mapping, keeping all edition slugs seen for each URL. A concurrent writer may have added a protected duplicate after lookup. Include the combined mapping once in Step 8's internal run report for manual review and use it for schema exclusions in item 11.

11. Do NOT hand-stamp `schema_version`. After the state write, run the deterministic stamper (owner migration per `references/state-management.md` "Lifecycle writes"). Pass one `--exclude-slug=<slug>` argument for every distinct slug in the combined `ambiguous_urls` mapping from item 10, even if the lookup returned no eligible entries. For example, for a group with `ridge-2026` and `ridge-2027`, run:

   ```bash
   python3 /home/node/.claude/skills/tessl__check-cfps/scripts/stamp-schema-version.py \
     --exclude-slug=ridge-2026 --exclude-slug=ridge-2027
   ```

   Run the stamper without exclusion arguments when `ambiguous_urls` is empty. It migrates other legacy records to schema version 2 and initializes their known submissions. Excluded editions retain their stored schema and lifecycle fields. The stamper rewrites the file only when a record changes and prints `{"total": M, "stamped": N}`. Surface any non-zero exit.

12. Do NOT hand-write the top-level `_last_checked`. After stamping schema versions, run the deterministic freshness stamper — the single writer of `_last_checked`:

   ```bash
   python3 /home/node/.claude/skills/tessl__check-cfps/scripts/stamp-last-checked.py
   ```

   It is **evidence-gated** (jbaruch/nanoclaw-conferences#8): it advances `_last_checked` only when the `verify-sessionize.py` driver left a `verify-evidence.json` marker for this run showing ≥1 entry resolved from a live response (or there was nothing to verify). Output on a clean stamp: `{"_last_checked": "<iso>", "verification": "live"|"none-required"}`, exit 0. If verification did not happen (driver skipped, or a total Sessionize outage), it does NOT advance the heartbeat — it writes `_last_checked_skipped` and **exits 3**: treat that exit like a stamp failure (do NOT proceed to clear the checkpoint in item 13; report a skipped-verification run). On exit 3, ALSO invalidate the verification stages so a same-day retry re-runs Step 5 live instead of resuming the failed evidence (jbaruch/nanoclaw-conferences#31):

   ```bash
   python3 /home/node/.claude/skills/tessl__check-cfps/scripts/run-state.py invalidate verify working_set verify-evidence
   ```

   Earlier stages (`fetch`, `candidates`) stay checkpointed — only the failed verification and everything downstream of it re-runs. Exit 1 means the state file is missing/unreadable — surface it. Freshness lives here, not in per-record `updated`.

13. The run completed successfully — clear the resume checkpoint store so the next run starts fresh:

   ```bash
   python3 /home/node/.claude/skills/tessl__check-cfps/scripts/run-state.py done
   ```

   Only here, after the state write and both stampers succeeded — and only if the freshness stamper (item 12) exited 0. If the stamper exited 3 (verification not evidenced) or an earlier step failed and you stopped, do NOT clear — the saved stages let a same-day retry resume (`references/run-state.md`).


## Guarded backfill commits

For a delayed model backfill, retain the original source record mapping alongside its judgments. Produce the fingerprint file with the read-only snapshot mode:

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/commit-state.py --snapshot < original-records.json > expected-digests.json
```

Stdin maps each proposed slug to its original record or JSON null for an absent source. Stdout maps those slugs to canonical fingerprints; the script owns their encoding. Exit 1 emits a repair diagnostic and no snapshot. Snapshot mode never opens the state file.

Supply the proposed working set on stdin to the guarded commit:

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/commit-state.py --expected-digests expected-digests.json < proposed-records.json
```

The committer checks the original sources under its state lock. Its guarded output adds `skipped_changed`, listing preserved records that changed after the snapshot. Re-read those sources before proposing another change. Missing or malformed fingerprints exit 1 without writing state. Without the flag, the Step 8 input/output contract remains unchanged.

After a successful guarded write, run the owner's schema stamper from item 11:

```bash
python3 /home/node/.claude/skills/tessl__check-cfps/scripts/stamp-schema-version.py
```

Abort on stamper failure. The guarded procedure grants no relevance verdict, freshness claim or operator authority. It does not advance the cadence cursor or freshness heartbeat.

### Submission confirmation handoff

For a `commit-state.py --submission-confirmed --report-committed` write, the
stdout JSON includes a `committed` array such as
`[{"edition": "example-2027", "revision": 2}]`. The writer captures each
edition's final lifecycle revision under the state lock and reports it after
the write succeeds. Each edition whose revision advanced appears once. Skipped
records and replays that leave the lifecycle revision unchanged produce no
entry. An empty array means no lifecycle revisions advanced. Omit
`--report-committed` to keep the standard commit summary.
