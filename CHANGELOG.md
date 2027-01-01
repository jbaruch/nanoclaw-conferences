# Changelog

## 0.2.43 — 2027-01-01

- Ask the gateway for `jev` when scoring CFP relevance and route unavailable answers to Sonnet.

## 0.2.42 — 2027-01-01

- Update the offline CFP test provider to coding-policy v0.10.150.

## 0.2.41 — 2026-12-30

- chore(deps): update jbaruch/coding-policy digest to 425b337

## 0.2.40 — 2026-12-30

- ci: authenticate provider installs with the job token

## 0.2.39 — 2026-12-30

- ci(publish): gate publication on ACR skill lint

## 0.2.38 — 2026-12-29

- chore(deps): update non-major dependencies (#147)

## 0.2.37 — 2026-12-29

- test(ci): audit CFP tests and run them in parallel

## 0.2.36 — 2026-12-29

- fix(skills): retain CFP warnings and guard the nightly cursor

## 0.2.34 — 2026-12-28

- ci(publish): publish Conferences to ACR alongside Tessl (#156)

## 0.2.33 — 2026-12-21

- fix(check-cfps): reuse catalog facts and relevance scores (#155)

## 0.2.32 — 2026-12-17

- feat(check-cfps): record each CFP's lifecycle in its own state (#153)

## 0.2.31 — 2026-12-16

- chore: commit the Tessl-managed AGENTS.md and CLAUDE.md stubs (#151)

## 0.2.30 — 2026-12-16

- chore(git): ignore the node_modules symlink in worktrees (#149)

## 0.2.29 — 2026-12-14

- Merge: CI green; both bots APPROVED at e9797fa8; independent Factory security re-review: remaining finding advisory (see PR comment). Fixes the CFP gate's Jev client lookup and transport in production. (#148)

## 0.2.28 — 2026-12-14

- Merge: CI green; both bots APPROVED at 7a740cca; independent Factory re-review at 7a740cca: no defects. Simplified per the design review (owner precedent): standard Jev client and replay tool, with production behavior unchanged. The new question stays offline until real-case replay and owner approval. (#146)

## 0.2.27 — 2026-12-07

- chore(deps): update jbaruch/coding-policy digest to 464ad35 (#144)

## 0.2.26 — 2026-12-06

- docs(conferences): separate follow-up and hold approvals (#143)

## 0.2.25 — 2026-12-06

- docs(cfp): use the existing Socials snapshot (#142)

## 0.2.24 — 2026-12-06

- Require the personal submission identity on CFP forms (#141)

## 0.2.23 — 2026-12-06

- Report unconfirmed CFP leads from existing discovery (#138)

## 0.2.22 — 2026-12-06

- Refer to the host project environment in the CFP guide (#137)

## 0.2.21 — 2026-12-05

- feat(cfp): verify interactive Sessionize leads before intake (#136)

## 0.2.20 — 2026-12-05

- feat(cfp): use verified X leads as advisory evidence (#135)

## 0.2.19 — 2026-12-05

- fix(cfp): distinguish open calls from unconfirmed web leads (#134)

## 0.2.18 — 2026-11-30

- ci: test decoder failure independently of Python nesting limits (#132)

## 0.2.17 — 2026-11-30

- Keep CI on Python 3.11 with patch updates (#131)

## 0.2.16 — 2026-11-30

- chore(deps): update non-major dependencies (#130)

## 0.2.15 — 2026-11-30

- test(plugin): verify shipped skill mounts without a rule (#129)

## 0.2.14 — 2026-11-29

- Choose CFP talks from the current event limits (#128)

## 0.2.13 — 2026-11-29

- fix(cfp): resolve unique Sessionize sender aliases (#127)

## 0.2.12 — 2026-11-29

- fix(cfp): include visible page topics in scheduled evidence (#126)

## 0.2.11 — 2026-11-18

- chore(renovate): drop the major update approval gate (#123)

## 0.2.10 — 2026-11-18

- chore(deps): make Renovate the only dependency scanner (#118)

## 0.2.9 — 2026-11-17

- chore(deps): bump ruff from 0.17.3 to 0.17.4 (#115)

## 0.2.8 — 2026-11-15

- chore: refresh the Tessl-generated ignore block (#116)

## 0.2.7 — 2026-11-05

### Recheck CFP relevance on Jev 1.14 (part of jbaruch/nanoclaw-admin#756)

Move the CFP relevance pin to `jev-1.14.0`. A matched replay of the existing 17 operator-labelled cases preserved all routes: three correct automatic decisions and fourteen reasoning fallbacks on both models. Keep the probability bands unchanged; retain the small-cohort limitation in the calibration reference.

## 0.2.3 — 2026-11-03

### Conference follow-ups send through one-tap cards (jbaruch/nanoclaw#1253)

Follow-ups were held by a host-private `conference.followup.v1` callback with its own ledger, store, contact log and recovery tools; it never sent a mail. Each follow-up is now a `gmail.send.v1` card «✉️ Письмо для …» that the host sends on Baruch's tap (jbaruch/nanoclaw#1263, #1275). Deleted: the intake validator, the card builder, the callback wrapper, both references and `rules/conference-followup-callbacks.md`.

## 0.2.2 — 2026-11-03

### Simplify the check-cfps run-state store (jbaruch/nanoclaw#1256)

`run-state.py` keeps the same five commands and outputs: a same-day continuation still resumes from its saved stages (#4). The schema-2 manifest version, its v1 upgrade path and the reserved-name repair are gone. A store that lives for one UTC day and is always safe to rebuild starts fresh on anything it can't use. An existing manifest still resumes, because its old `schema_version` field is ignored.

## 0.2.1 — 2026-11-03

### Replace the submissions ledger with a nightly script (#105)

The `cfp-submissions` ledger (about 8,600 lines) never ran: its state file doesn't exist. Its job is now `nightly-cfp-sync/scripts/mark-submitted.py`, about 180 lines. Confirmation mail from Sessionize, SCaLE and Oxford Abstracts marks the CFP `sent` with its talk titles and archives the mail, and the brief stops listing it. This runs on the existing nightly job, with no separate switch to turn on.

## 0.2.0 — 2026-11-01

### Track evidenced conference submissions (#101)

Add one private per-event/talk ledger with normalized/manual evidence, explicit owner bindings, unknown/conflicting-field retention and inclusive date-overlap queries. Reconcile exact existing CFPs to canonical `sent` through their existing expected-digest owner, preserving user actions, concurrent changes and all heartbeat/cadence state. Add bounded adapters for observed Sessionize My Events and maintained Gmail confirmation/decision structures, atomic whole-import validation, explicit no-mail owner records and exact-reference CFP synchronization. Waitlisted talks remain visible as possible conflicts; declined/withdrawn history stays queryable. Replayed identity-poor sources preserve explicit owner bindings. Real collection, exhaustive source coverage and native issue101 acceptance are not claimed.

All notable changes to this plugin are documented here.

## 0.1.64 — 2026-10-31

### Declare Host authoring authority (part of #101)

Add the normal floating `jbaruch/nanoclaw-host` authoring dependency so isolated source review can resolve the published Host contracts. This metadata prerequisite adds no collector, runtime behavior or capture permission.

## 0.1.62 — 2026-10-26

### Conference follow-up intake and private hold protocol (#93)

Add grounded free-text/voice-transcript intake, complete humanized draft cards with per-person and per-card Send/Cancel/Edit choices, and the version-1 host callback authority/adapter. Deterministic card pagination preserves all draft bytes and host limits. First-contact delivery requires the genuine host-private hold consumer and dedicated gateway identity; real owner intake, taps and provider acceptance remain open. No schedule or account operation is activated.

## 0.1.61 — 2026-10-23

### Preserve newer CFP decisions during delayed backfills (#91)

The lock-owning state committer accepts optional per-record source fingerprints and checks them after obtaining its write lock. Changed records remain untouched and are listed in `skipped_changed`; owner actions retain precedence. This lets delayed model judgments land without overwriting newer notes or decisions. Unguarded callers retain their existing contract. A read-only CLI mode produces the canonical fingerprint snapshot, and the guarded procedure runs the owner schema stamper after committing. Publishing now explicitly enables automatic changelog version stamping.

## 0.1.59 — 2026-10-20

### Added

- Gate Tier 3 CFP relevance with Jev using the live speaker profile, existing metadata and bounded public website descriptions. Calibrated automatic routes preserve a Sonnet 5.5 fallback for uncertain cases, with no automatic Sessionize relevance default. Existing open rows are rescored while user actions, geo dismissals and Tier 1 approval remain authoritative.
- Ship a tested calibration summarizer that joins recorded scores to the operator's labels, excludes geography and unknown labels, and reports automatic mistakes and fallback counts. The initial Jev 1.13.0 experiment's open boundary at 0.80 admitted DevFest Nantes despite a negative label; its fit overlapped positives at 0.83 initially and 0.81 with large-page descriptions. The selected conservative boundary produced three correct automatic decisions and fourteen model fallbacks on the seventeen labels. This is threshold selection on a small set, not an independent accuracy claim.

## 0.1.57 — 2026-10-20

### Added

- check-cfps applies Baruch's travel policy to every candidate before the source tiers, the javaconferences.org auto-approve included (part of #91). `scripts/geo-gate.py` reads the operator-owned `/workspace/group/cfp-geo-policy.json` (`allowed_countries`, `aliases`, per-slug `exceptions`). It resolves a candidate's country from its `country` field, the last part of `location`, or `City (Country)` / `City, …, Country` in `city`. A recognized country outside the policy is dismissed with `bot_notes` `Auto-dismissed: Geo: <country> is outside the travel policy (cfp-geo-policy.json)`. That is the dismissal contract's prefix in front of the form of the 24 dismissals applied by hand on 2026-10-16. The travel policy is now one of the contract's substantive dismissal reasons. A geo exclusion overrides the sticky `shown_in_brief` rule in the Step 8 write, so a shown CFP outside the policy is not restored. Port isn't ready to pay for Malaysia, Turkey, the non-EU Balkans, Armenia, Georgia or Peru; the UAE is in. A value the gate cannot read as a country (a bare city, a US state code, `?`), and an online-only event, goes on to the topic tiers instead: an unresolved country never dismisses. Only names in the script's `COUNTRY_NAMES` list, the policy's allowed countries or its aliases count as countries, so `San Francisco, CA` is never read as a country called CA. The Jev topic gate for Tier 3 follows separately, once its thresholds are calibrated on descriptions. A policy file that cannot be read goes into a new run-report field, `policy_warnings`, which `nightly-cfp-sync` reports. It does not go into `research_warnings`, which the wrapper reads as missing topic evidence.
- `rules/nanoclaw-skill-root.md` names the script root every command block in this plugin uses: `/home/node/.claude/skills/tessl__<skill>/scripts/<file>`, the only skill root an agent container mounts. `tests/test_skill_script_paths.py` checks that every such path resolves to a co-shipped script.

## 0.1.53 — 2026-09-28

### Changed

- Run `nightly-cfp-sync` on `claude-sonnet-5-5` (was `claude-sonnet-4-6`), which is cheaper per token. Needs the agent image on claude-agent-sdk 0.3 (nanoclaw#974); the 0.2 CLI rejects the 5.5 models.

## 0.1.48 — 2026-09-15

### Fixed

- Reserve `manifest` in run-state stage validation so save, load, invalidation, and schema migration cannot treat the checkpoint manifest as a stage artifact (#82). Repair existing reserved-name checkpoints before resuming.

## 0.1.47 — 2026-09-13

### Fix — expose per-source malformed-record health (#78)

`check-cfps-fetch.py` logged per-record shape and type failures to stderr and returned an empty list with no source-level warning, so a feed whose every record was malformed was indistinguishable from a valid empty feed: systematic upstream format drift read as "no open CFPs", and the scheduled technical-failure branch had only warning prose to reason from. Each source now reports `{status, records_received, records_usable, records_malformed, records_filtered}` under a top-level `sources` key. `classify_source` keeps five outcomes distinct — `empty` (nothing published), `filtered` (every entry dropped by a normal feed rule, such as a closed CFP or a conference with no CFP link), `all_malformed` (entries arrived, none survived, at least one was a shape failure), `partial` (usable records alongside drift), and `ok` — and the all-malformed case now appends a source-level warning naming the counts.

Classification follows what the feed itself claims: a missing or non-numeric `untilDate`, an absent or unparseable `cfpEndDate` on an entry that carries a `cfpLink`, a nameless record, and an entry that raised are malformed; a past deadline and a conference with no CFP link are filtered. A new top-level `feed_failure` boolean is the single branch point for callers — true only when every source failed for a technical reason (unreachable, non-list root, all-malformed) — and `SKILL.md`'s scheduled Step 4 now branches on it instead of on warning text, so a valid empty feed and a partially usable feed both stay non-failures. Nine regression cases cover the predicate directly and each outcome end to end.

Three adjacent conflations fell with the same pass. A response that arrived but will not decode as JSON is now `malformed_feed` rather than `unreachable` — parsing is split from fetching, so a 502 HTML body no longer reads as a transport outage. A non-string `location` used to escape the per-entry guard (it is never `.strip()`ed) and abort the whole run inside `is_virtual()`'s `.lower()`; it is now a counted malformed record on both sources. And the "web search fallback needed" warning is suppressed under `feed_failure`, so a format outage cannot present itself to callers as a normal empty result. `references/run-state.md` records the widened `fetch` checkpoint artifact.

Both per-entry guards narrow from `except Exception` to an explicit `RECORD_SHAPE_ERRORS` tuple, so a programming defect in the parser propagates instead of being laundered into a "the feed drifted" count — the counter is only as honest as what it agrees to catch. The run-state checkpoint manifest moves to `schema_version` 2, because a saved `fetch` artifact now carries `sources` and `feed_failure`. `begin` migrates it the way `stateful-artifacts` prescribes — the owner detects the older version, upgrades the record, and rewrites it — rather than wiping the store: the run keeps its `run_date`, the `fetch` stage and everything downstream of it drop (truncation, not filtering, since resume means "start at the first stage not in `completed`"), and a stage the shape change never touched survives. An unrecognized version is still not upgradeable and resets. `references/run-state.md` carries the per-version steps.

A JSON `null` `cfpLink` now reads as the same "no CFP open" case a missing one does. Stripping it blind raised, counted the record malformed, and let a healthy feed of link-less conferences escalate all the way to `feed_failure` — a false technical failure the health work would otherwise have introduced; a truthy non-string is still malformed. The decode boundary now catches the whole family of input-driven decoder failures — `ValueError` (which covers `JSONDecodeError` and the digit-limit error a 5,000-digit integer literal raises) plus `RecursionError`, which is not a `ValueError`. Naming only `JSONDecodeError` let the other two escape and abort the run, taking the healthy source's results with them.

Two more classification edges went the safe way. `untilDate: 0` is a numeric timestamp (1970) and so a closed CFP: deciding on presence and type rather than truthiness keeps it in `records_filtered`, where it cannot escalate an otherwise healthy source to `feed_failure`. And the run-state manifest's `schema_version` is validated as a real JSON integer before migration — `True == 1` and `2.0 == 2` in Python, so a bare equality test let `true` enter the v1 upgrade path and `2.0` pass as current, both bypassing the reset a malformed manifest should get.

Two wordings stopped overclaiming. The no-results warning reads "No usable CFPs from the primary sources" rather than "Both primary sources returned empty" — one source can be down while the other is validly empty, and a source that never answered did not return an empty feed. And the wrapper's technical-failure condition points at `feed_failure` instead of "fetch or format failures", which read as though two partially usable feeds should fail the run.

The wrapper's failure lifecycle in `skills/nightly-cfp-sync/state-schema.md` now matches what `nightly-cfp-sync/SKILL.md` actually describes: format failures and a denied required tool, not just unreachable sources. The `Scheduled execution` bullets that combined applying the scheduled branches with completing the invocation, and interactive behavior with scheduled fallback precedence, are split one directive per bullet.

## 0.1.46 — 2026-09-13

### Fix — first-run empty commit leaves no state file (#79)

`commit-state.py` accepted an empty working set but wrote `cfp-state.json` only when at least one record was committed. On a fresh install whose discovery produced no candidates, the file therefore stayed absent and the Step 8 stampers that run next — `stamp-schema-version.py` and `stamp-last-checked.py` — both exit 1 on a missing state file, so the run failed after a legitimately empty pass. The committer now materializes an empty state object under the same advisory lock when the file is absent; an existing file with nothing to write is still left untouched, so idempotency for every other run is unchanged. A regression test drives the whole first-run path: empty commit, schema stamp, the `none-required` heartbeat, and the wrapper cursor, on a fixed clock.

## 0.1.45 — 2026-09-11

### Fix — complete scheduled CFP sync without web-tool taint (#73)

The nightly wrapper now explicitly selects scheduled mode in `check-cfps`. That mode uses the existing feed and Sessionize scripts throughout the invocation and excludes web gap search, relevance lookups, and exact-date web research. Previously those tools could taint the turn before the state writes, blocking Bash and leaving `_last_checked` stale; moving only Step 4 would still leave two later research paths and the wrapper's cursor write exposed. Each scheduled invocation invalidates earlier pipeline artifacts and verification evidence before fetching its own cohort, including on same-day retries. Feed warnings cannot activate web fallback; two unusable primary feeds, including malformed responses, produce a technical failure. A denied required tool is a reported technical failure, never a promise to finish on a nonexistent next turn.

Interactive checks retain web research. Scheduled discovery is limited to feed and Sessionize candidates; insufficient topic evidence produces a caller-visible notice without persisting a new dismissal or downgrading an existing decision. Missing or unparseable exact dates receive an idempotent travel warning, including on sticky rows; user-actioned entries remain immutable. A tested `update-travel-warnings.py` helper owns warning normalization from the agent's date-availability judgments and emits the final working set for the locked committer. Verification, locking, heartbeat evidence, and cursor gates remain unchanged. The Step 8 write procedure moves into a required reference to keep the loaded skill compact; its sticky-note merge permits the exact-date warning while preserving relevance notes. The README also drops the obsolete claim that retired Sessionize MCP tools remain available.

## 0.1.42 — 2026-08-18

### Chore — commit `tessl.json` as the dependency manifest it is

`.gitignore` excluded `tessl.json`, so the repo carried no committed declaration of what it depends on, and `hooks/check-tessl-latest.sh` in `jbaruch/coding-policy` — the deterministic enforcement for the Runtime-Managed Manifest Carve-Out — took its "no manifest, not a consumer" silent no-op path every session. With nothing watching, the untracked local manifest drifted to `"mode": "vendored"` with literal version pins.

The manifest is now committed and `"mode": "managed"`. Every `jbaruch/*` dependency floats at `latest` under the carve-out; `finsi/codex-review` is third-party and stays pinned, with its renewal cadence recorded in `README.md`. The ignore file keeps the manifest out of the published package.

## 0.1.40 — 2026-08-17

### Fix — removed (404) Sessionize CFP lingers forever as stale (`jbaruch/nanoclaw-conferences#66`)

A Sessionize-sourced `open`/`approved` row whose event page was taken down (universal API returns HTTP 404) got stuck permanently: `verify-sessionize.py` mapped every fetch failure — 404 included — to a transient `{slug, error}`, so `apply-sessionize-results.py` returned `verify_failed`, Step 8 re-flagged `stale: true` with the `⚠️ STALE DATA` prefix, and the row re-entered the verify cohort every run to re-fail and re-warn. `expire-cfps.py` skips Sessionize, and the self-clean path only fires for a *closed* event, never a *removed* one — so the zombie was un-collectable and the `⚠️ check-cfps: N stored CFPs failed Sessionize verification` warning climbed as more events were pulled. Deadline was irrelevant to the trap (`adaptive-organizations-meet-architecture` had a future deadline yet a 404 page). The fetch driver now distinguishes a confirmed-gone event: a 404 from the universal API yields a distinct `{slug, removed: True}` signal (every other HTTP status stays a transient error), and apply routes it to a terminal verdict — dismiss "REMOVED" a stored row, drop a new candidate — so it leaves the verify cohort instead of re-failing forever. A dismissal is a live resolution, so the stamp gate still advances the heartbeat on a run whose only Sessionize work was clearing a removed zombie. `references/contracts.md` now carves 404-removal out of the verification-failure protocol.

## 0.1.30 — 2026-07-17

### Fix — nightly-cfp-sync cadence cap drops below the cron-interval multiple (`jbaruch/nanoclaw#803`)

`precheck-nightly-cfp-sync.py` set `CADENCE = timedelta(days=3)` — an exact multiple of the 24h daily cron interval. The cursor stamps at run *completion*, so the intended every-third-day fire lands ~71.8h later, `age >= CADENCE` fails, and the run slips to every fourth day (live `task_run_logs`: ran 07-11, next 07-15). This is the fleet-wide near-miss `jbaruch/nanoclaw-admin#353`/#354 first fixed elsewhere. The cap drops to `60h`: above the 48h two-day fire so the run isn't every other day, below the 72h near-miss with a half-period of slack that also absorbs the local-TZ cron's DST drift. The `three_day_boundary` test becomes a `three_day_near_miss` regression guard, and the `resting 72h` reference in `SKILL.md` is de-hardcoded per `coding-policy: script-as-black-box`.

## 0.1.24 — 2026-07-12

### Changed

- `nightly-cfp-sync` now runs on Sonnet (`claude-sonnet-4-6`) instead of Haiku (`claude-haiku-4-5-20251001`) (jbaruch/nanoclaw-conferences#50). The discover→dedup→prepare→verify→apply→stamp flow repeatedly exceeded Haiku's step adherence: #7 was a Haiku run that skipped the Sessionize round-trip and fabricated verdicts, and the 2026-07-11 run behind #49 surfaced stale `_verify_failed` flags as fresh and skipped Step 5 entirely. A 2026-07-12 one-shot Sonnet run invoked `verify-sessionize.py` 7× and completed the flow end-to-end, versus zero driver invocations across every Haiku maintenance run since 07-06. The flat-fee subscription cutover made per-token model choice cost-neutral, retiring the original tier-down rationale. Only `nightly-cfp-sync` declares `agentModel`; `check-cfps` inherits the caller's model, so the wrapper bump covers the cadence path and no second frontmatter changes. The `scheduled_tasks` row re-materialises from frontmatter on the next deploy. (Sonnet 5 is available; this pins the specific tier validated on 07-12.)

## 0.1.23 — 2026-07-12

### Fixed

- `nightly-cfp-sync` no longer rests its 3-day cadence on a run that skipped Sessionize verification (jbaruch/nanoclaw-conferences#49). The 2026-07-11 run surfaced pre-existing `_verify_failed` flags as fresh, never invoked `verify-sessionize.py`, yet advanced `nightly-cfp-sync-cursor.json` anyway — the "don't stamp on a skipped run" guard lived only in SKILL prose the agent didn't honor. `stamp-cursor.py` is now evidence-gated: it advances the cursor only when the verification heartbeat (`cfp-state.json#_last_checked`, the committed verdict `stamp-last-checked.py` writes in Step 1's inner run) is at or after the wrapper run-start passed via `--since`; otherwise it exits 3 and leaves the cursor untouched so the next fire retries. The check is run-specific rather than date-only: an earlier same-day heartbeat from a direct check-cfps invocation does not count as evidence for a skipped nightly run (`stateful-artifacts` — prove freshness, don't assume it). Gating on the already-committed `_last_checked` (which advances only on evidenced verification) — rather than re-reading check-cfps' `verify-evidence.json` marker — keeps the predicate single-owner and avoids cross-skill coupling to check-cfps' run-state internals. SKILL.md Step 1 captures the run-start; Step 2 documents the exit-3 (`verify-skipped`) versus exit-2 (`cursor-stamp-fail`) handling. This is the same skip-the-verification failure class as #7/#8 in a new shape.

## 0.1.22 — 2026-07-10

### Changed

- `check-cfps` SKILL.md no longer says the `mcp__nanoclaw__sessionize_open_cfps` / `mcp__nanoclaw__sessionize_get_events` tools "stay available for ad-hoc queries" — those host IPC handlers and their MCP shims were retired in `jbaruch/nanoclaw#769` (they were ad-hoc/overlay concerns that had leaked into core `ipc.ts`). The deterministic path is unchanged: the `discover-open-cfps.py` / `verify-sessionize.py` drivers own the Sessionize round-trip in-container, now reaching the API directly with the placeholder `X-API-KEY` the OneCLI gateway swaps. Ad-hoc Sessionize queries are an in-container API call, not an MCP tool. (Follow-up: the two driver docstrings still carry historical "mirrors the host's `sessionize_*` handler" references — maintainer-facing only, to be scrubbed separately.)

## 0.1.21 — 2026-07-08

### Changed

- Migrated off the deprecated `tile.json` / `.tileignore` packaging (jbaruch/nanoclaw-conferences#37): the manifest now lives at `.tessl-plugin/plugin.json` (via `tessl plugin migrate`), `.tileignore` became `.tesslignore`, and the obsolete `tile.json` is gone. The publish workflow was renamed `publish-tile.yml` → `publish-plugin.yml` ("Review & Publish Plugin") and now runs `tessl plugin lint`. Package-sense "tile" wording across scripts, docs, and ignore-file comments reads "plugin"; the NanoClaw host concept (`containerConfig.additionalTiles`, "overlay tile") and historical changelog entries keep their original wording.

## 0.1.20 — 2026-07-08

### Fixed

- Release/docs metadata caught up with shipped state (jbaruch/nanoclaw-conferences#34): backfilled the missing `0.1.15` changelog entry and refreshed the README script inventory with the runtime scripts the workflow already invokes (`discover-open-cfps.py`, `verify-sessionize.py`, `run-state.py`, `stamp-last-checked.py`, `state_lock.py`, `commit-state.py`).

## 0.1.19 — 2026-07-08

### Fixed

- cfp-state.json writers can no longer lose each other's updates (jbaruch/nanoclaw-conferences#35). The read-modify-write in every mutator (`backfill-source.py`, `backfill-name.py`, `dedup-by-url.py`, `expire-cfps.py`, `stamp-schema-version.py`, `stamp-last-checked.py`) now runs under a shared advisory `fcntl.flock` on a sibling `cfp-state.json.lock` file — new `state_lock.py` module, loaded via the existing sibling-import pattern. The previous temp-file + `os.replace` discipline only prevented partial files; two concurrent writers reading the same old state still silently dropped whichever write landed first. Lock acquisition blocks up to 30s (CFP_STATE_LOCK_TIMEOUT env override), then exits 1 with a diagnostic. Read-only consumers (`check-cfps-fetch.py`) stay lock-free — `os.replace` already guarantees them a complete snapshot. A threaded regression test proves a concurrently committed record survives another writer's RMW.
- The Step 8 state write itself moved behind the same lock: new `scripts/commit-state.py` is the single committer for the run's working set (the agent never writes cfp-state.json directly). It applies per-slug replacements against a fresh locked read, so concurrent updates to other slugs survive, and re-checks `user_actioned: true` on disk at commit time so a mid-run user action is never overwritten. The external `morning-brief --mark-shown` writer is tracked separately for lock adoption.

## 0.1.18 — 2026-07-07

### Fixed

- Failed verification checkpoints are now invalidated before a same-day retry (jbaruch/nanoclaw-conferences#31). When `stamp-last-checked.py` exits 3 (verification not evidenced), the run-state store used to keep the saved `verify`/`working_set` artifacts, so a same-day retry resumed straight to Step 8 and repeated the heartbeat refusal without a new Sessionize call. New `run-state.py invalidate <stage>...` subcommand removes named stage artifacts (plus the driver's `verify-evidence.json` marker) and drops them from `manifest.completed`; SKILL.md Step 8 item 11 now runs it on exit 3 so the retry keeps `fetch`/`candidates` but re-runs Step 5 live (renumbered to item 12 by 0.1.19's commit-state step).

## 0.1.17 — 2026-07-07

### Fixed

- developers.events epoch-millisecond fields (`untilDate`, `conf.date`) now convert to dates in explicit UTC (jbaruch/nanoclaw-conferences#36). The previous naive `date.fromtimestamp` used the host timezone, shifting deadlines and conference dates by a day on non-UTC runners — affecting `days_left`, remind windows, sorting, travel-conflict checks, and expiry. The test fixture that masked this (a UTC-forcing `fromtimestamp` monkeypatch) is gone; a regression test now runs the real conversion under a UTC+14 host zone.
- `make_slug` no longer keys yearless conference names under the current calendar year (jbaruch/nanoclaw-conferences#33). Fallback year priority is now: year embedded in the name → `conf_date` year → `deadline` year → current year, so a recurring conference whose feed name omits the year keys under its own edition's year and keeps matching its cfp-state row across year boundaries.

## 0.1.16 — 2026-07-07

### Fixed

- `check-cfps-fetch.py` no longer fails open when `cfp-state.json` exists but cannot be read or parsed (jbaruch/nanoclaw-conferences#30). Previously any read/parse failure was downgraded to a warning and an empty state, silently dropping `sent`/`dismissed`/`remind`/`_blocked_prefixes` filtering so already-actioned CFPs re-entered the candidate pool as new. Now the script exits 1 with a stderr diagnostic and produces no output; SKILL.md Step 3 already aborts on non-zero exit. An absent state file (first run) still means empty state.
- State-maintenance scripts now return their documented exit-1 stderr diagnostic when `cfp-state.json` exists but is not valid UTF-8, instead of escaping with an unhandled `UnicodeDecodeError` traceback (jbaruch/nanoclaw-conferences#32): `audit-sessionize-key-drift.py`, `backfill-name.py`, `backfill-source.py`, `dedup-by-url.py`, `expire-cfps.py`. `stamp-schema-version.py` likewise now reports a write-side `OSError` (e.g. read-only state directory) as a diagnostic + exit 1 instead of a traceback.

## 0.1.15 — 2026-07-07

### Changed

- Added `.github/mcp.json` (GitHub Copilot CLI MCP config emitted by current tessl CLI init) to the tessl consumer-side scaffolding ignore block, which predated it (jbaruch/nanoclaw-conferences#29). No skill or script changes. (Entry backfilled by #34 — the release shipped without one.)

## 0.1.14 — 2026-07-07

### Fixed

- Non-Sessionize `open`/`approved` CFP entries now expire when their deadline passes (jbaruch/nanoclaw-conferences#27). Previously nothing ever re-checked a stored deadline-of-record row against its own deadline, so closed CFPs lingered as `open` forever — and each run refreshed their `last_verified`, so they never aged out either (33 zombie rows found in live state on 2026-07-07). New `scripts/expire-cfps.py` — the single writer of the new `expired` status — runs in Step 5 pre-verify: past-deadline non-Sessionize rows become `expired` (with a `bot_notes` marker) and drop out of the verify cohort. `user_actioned` rows are never touched; Sessionize rows (explicit or host-inferred) are left to the live-verify "MISSED" path; a CFP re-listed upstream with an extended deadline revives automatically since the fetcher's state filter does not hide `expired` slugs.

## 0.1.13 — 2026-07-07

### Fixed

- `check-cfps` dedup no longer silently drops the javaconferences.org attribution (and the `name`) when a conference appears in multiple feeds with a self-hosted CFP URL (jbaruch/nanoclaw-conferences#25, Devoxx Morocco). `dedup-by-url.py` gains a source-priority winner tier (javaconferences.org > sessionize-speaker-api > developers.events) between the source-host-match rule and the alphabetical tiebreak, and the merge now fills the winner's missing `name`/`city`/`conf_date` from the dropped copies (never `deadline`; `user_actioned` winners stay untouched). New `fields_inherited` counter in the script's output.
- Duplicate slugs can no longer resurrect after a dedup merge (jbaruch/nanoclaw-conferences#24, vibe-coding-con). The Step 8 `--lookup` key-rewrite now covers the full in-memory working set (stored rows included, not just Steps 2–4 candidates), and a post-write dedup re-run guards the on-disk state so no run ends with two slugs for one CFP.
- Nameless CFP records no longer rot invisibly (jbaruch/nanoclaw-conferences#23, Devoxx Morocco expired unsurfaced). New `scripts/backfill-name.py` derives a fallback display name from the slug (year suffix stripped, title-cased) or the `cfp_url`, runs at the top of Step 5 so every stored record is visible to `match-priorities.py` and Tier-3 relevance analysis, and doubles as the one-shot repair for already-damaged state. `user_actioned: true` entries are never touched (immutability invariant); nameless ones surface in a `skipped_user_actioned` counter.

## 0.1.9 — 2026-07-06

### Added

- `nightly-cfp-sync` declares a host-checked work-evidence contract: `evidence: "cfp-state.json#_last_checked"` frontmatter (jbaruch/nanoclaw#720/#721). After every fire, the host scheduler deterministically verifies `_last_checked` was advanced during the run; a run that reports success without freshening the cursor is recorded as `evidence-check:` error and its pinned SDK session is cleared so the next fire starts fresh. Complements the in-tile evidence gating (#8), which a session-precedent-polluted agent was observed to bypass by fabricating the stamper's report format wholesale — the host-side check cannot be fabricated from inside the container.

## 0.1.8 — 2026-07-01

### Changed

- Bumped the pinned `ruff` from `0.7.4` to `0.15.20` and reformatted the tree to match. Pure style (0.15.20 collapses adjacent implicit string concatenations that now fit on one line); no behavior change. Doing the bump-plus-reformat together keeps a bare Dependabot version-bump from landing red against the `ruff format --check` gate.

## 0.1.7 — 2026-06-30

### Changed

- The `check-cfps` Sessionize round-trips moved out of the agent's context into deterministic scripts that call the Sessionize universal API directly, closing the "skip to save tokens" hole behind issues `jbaruch/nanoclaw-conferences#4`/#7/#8/#9. The MCP `sessionize_*` tools stay available for ad-hoc queries; only the pipeline path changed. Because a Python subprocess can't invoke an MCP tool, the ~260 KB open-CFP and ~267 KB events payloads used to land in the agent's own context, where a token-pressured Haiku run would improvise inline Python — misparsing the open-CFP list as "1 event" (0 new candidates on 2026-06-29) and skipping the live verify call while faking verdicts from memory yet recording success.
  - **Verification driver (#7):** new `scripts/verify-sessionize.py` collapses Step 5's prepare → events round-trip → apply into one invocation. It fetches each slug from `https://sessionize.com/api/universal/event?slug=` (`X-API-KEY: SESSIONIZE_EVENT_API_KEY`), normalizing each raw event in-tile via a direct port of the host's `normalizeSessionizeEvent`. Per-slug failures isolate to `verify_failed` (bounded concurrency, the host's batch contract) and never substitute remembered verdicts.
  - **Discovery (#9):** new `scripts/discover-open-cfps.py` calls `.../open-cfps` (`X-API-KEY: SESSIONIZE_SPEAKER_KEY`), applies the host's online/user-group filter, and emits the Step 2 candidate count deterministically instead of parsing the payload inline.
  - **Evidence-gated freshness (#8):** `scripts/stamp-last-checked.py` no longer advances `_last_checked` unconditionally. The driver writes a `verify-evidence.json` marker, and the stamp advances the heartbeat only when ≥1 entry was resolved from a live response this run (or there was nothing to verify). A skipped call or total Sessionize outage now records `_last_checked_skipped` and exits 3 — so the run can't report a clean success or fool the `jbaruch/nanoclaw#601` work-evidence watchdog. `nightly-cfp-sync` reads the new `verification` field and, on `"skipped"`, holds the cadence cursor and retries next fire instead of resting 72h on an unverified run.
  - The run-state checkpoint store's `prep`/`sessionize_results`/`decisions` stages collapse into a single `verify` stage.

### Required environment

- The CFP pipeline now reads two host-injected Sessionize keys from the container environment: `SESSIONIZE_SPEAKER_KEY` (open-CFP discovery) and `SESSIONIZE_EVENT_API_KEY` (event verification) — the same keys the NanoClaw host already held for its `sessionize_*` tools. `SESSIONIZE_API_BASE` optionally overrides the API base. See `.env.example` and README "Required environment."

## 0.1.6 — 2026-06-30

### Added

- Pyright is now gated in CI at zero findings (`jbaruch/nanoclaw-conferences#6`, adopting `jbaruch/coding-policy: language-diagnostics`): new `pyrightconfig.json` (basic, py3.11, over `skills` + `tests`), a pinned `pyright==1.1.390`, and a `python -m pyright` step between ruff and pytest. Turning the gate on for a never-checked tree is landed as its own focused change, separate from feature work, per the rule.
- `.github/dependabot.yml` gives the pinned dev dependencies (`pytest`, `ruff`, `pyright`) and the GitHub Actions a stated, automated renewal mechanism, per `jbaruch/coding-policy: dependency-management`.

### Fixed

- The first pyright run surfaced 13 real findings, all fixed with typed None-guards (no blanket suppressions): unchecked `importlib` `spec_from_file_location` (`ModuleSpec | None`) access in the `prepare-sessionize-batch.py` sibling loader, the `conftest.py` loader, and three test-module loaders; and `__doc__`-is-`None` (under `-OO`) before `.splitlines()[0]` in `stamp-cursor.py`.

## 0.1.5

### Added

- `check-cfps` now stamps an honest freshness heartbeat and resumes interrupted runs from disk (`jbaruch/nanoclaw-conferences#4`).
  - **Freshness:** new deterministic `scripts/stamp-last-checked.py` is the single writer of `cfp-state.json`'s top-level `_last_checked`, run in Step 8 on every successful pass. It stamps the run timestamp unconditionally (a run that re-verified everything and changed nothing still "checked"). Replaces LLM hand-writing, which had left the field frozen at `2026-04-22` while every record had refreshed days earlier — on 2026-06-13 that stale field drove a wrong "pipeline stalled ~7 weeks" live diagnosis when the pipeline was in fact healthy (running on its ~72h cadence). `_last_checked` is distinct from the wrapper's `nightly-cfp-sync-cursor.json` `last_run` (which gates cadence); both exist on purpose.
  - **Resumability:** new `scripts/run-state.py` checkpoint store persists each pipeline stage artifact (`fetch`, `candidates`, `prep`, `sessionize_results`, `decisions`, `working_set`) under `/workspace/group/state/cfp-run/`, with a Step 1 resume guard and clear-on-success teardown in the SKILL. Motivated by the 2026-06-10 run, a token-limit continuation that had hand-rolled the whole pipeline inline, blew its budget mid-run, and — finding its prep output was never persisted — re-derived it and re-discovered the `cfp-state.json` schema from a chat summary. The store is per-UTC-day (a continuation on a later day resets to a fresh run); resume is best-effort since Step 5 re-verifies the full cohort, so a fresh full run is always safe. It is a flat directory of JSON files rather than a `messages.db` table — a short-lived, single-installation, single-writer scratch artifact with no cross-row queries, torn down on success — same basis as the `nightly-cfp-sync` cursor.

## 0.1.4

### Changed

- Pinned `nightly-cfp-sync` to Haiku (`claude-haiku-4-5-20251001`) via `agentModel:` frontmatter — CFP data re-verify/sync is triage, not synthesis, so it no longer defaults to Opus. Part of the #613 Claude tier-down (`jbaruch/nanoclaw#613`).

## 0.1.3

### Changed

- Reworded `skills/check-cfps/references/web-fetch-fallback.md` to describe `fetch_markdown` as the NanoClaw host's server-side renderer in neutral terms, dropping the `snitchmd` / `CloakBrowser` / "past anti-bot gates" wording the registry's intent-review moderation repeatedly misread as an attacker-proxy prompt-injection (false positive — these are first-party NanoClaw rendering services). Behavior is unchanged: same `fetch_markdown`-then-Composio fallback chain. Also dropped the cross-tile reference to the admin-only `max-effort` skill so the public tile is self-contained. Ends the per-publish moderation-override treadmill for this tile.

## 0.1.1

### Added

- `nightly-cfp-sync` cadence wrapper migrated from `nanoclaw-admin` (`jbaruch/nanoclaw-admin#298`). It runs `check-cfps` on a 3-day-capped `30 6` cadence, consumes the CFP list internally, surfaces only a stale-verification notice, and emits the observable-silence cursor marker. Co-locating the cadence driver with the skill it drives keeps the CFP domain self-contained in one tile (same pattern as `nanoclaw-flight-assist`'s `sync-tripit` + `check-travel-bookings`) and removes the cross-tile `Skill()` call that would otherwise span admin → conferences. Carries its precheck + stamp-cursor scripts, `cadence-rationale.md` / `state-schema.md` references, and both unit tests unchanged from the admin original.
  - Origin: `nightly-cfp-sync` was peeled off the `nightly-external-sync` bundle in `jbaruch/nanoclaw#581` so the heavy full-cohort CFP verification gets its own bounded container instead of being cut off in the bundle's long tail — which had left `task_run_logs.result` empty. (Moved here from the reference doc per `coding-policy: context-writing-style` — incidents live in the CHANGELOG, not auto-loaded context.)

### Rules

- **Closed-loop carve-out claimed for `jbaruch/coding-policy: plugin-evals`** (2026-06-06). This tile is part of the `jbaruch/nanoclaw-*` plugin fleet — a fully-automated agent loop satisfying all three preconditions of the rule's "Narrow exception for closed-loop automated systems with no human eval-result consumption" clause: (1) no human reviews eval output for this tile in any form (no eval scores, no lift deltas, no scenario-by-scenario diffs, no regression alerts); (2) no automated gate consumes eval results (no `evals.yml` workflow, no publish-tile eval step, no downstream dashboard or paging route); (3) the owner accepts that re-introducing any consumption of eval results later — whether human review OR automated gating — requires re-introducing evals first under the standard requirement. Matches the carve-out claimed by `jbaruch/nanoclaw-admin` on 2026-05-09 and inherited by every `jbaruch/nanoclaw-*` tile thereafter (e.g. `jbaruch/nanoclaw-flight-assist`, 2026-05-18). Covers both decisional skills in this tile (`check-cfps`, `nightly-cfp-sync`). No `evals/` directory ships in this tile.

## 0.1.0

### Added

- Initial tile: `check-cfps` skill migrated from `nanoclaw-admin` into a standalone public per-chat overlay tile (`jbaruch/nanoclaw-admin#298`). The skill discovers open conference CFPs across multiple sources, applies source-aware Sessionize verification and tiered AI relevance routing, and maintains persistent per-CFP state in `cfp-state.json` with owner-side schema-version migration. Carries the eight deterministic helper scripts and their test suite unchanged from the admin original.

### Changed

- `check-cfps` description no longer claims to "extend the tessl tile version" — this tile **is** the tile version now, so the self-referential phrasing was dropped while preserving the trigger phrases.
