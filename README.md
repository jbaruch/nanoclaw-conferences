# jbaruch/nanoclaw-conferences

Conference CFP discovery for NanoClaw. Finds open calls-for-papers relevant to the user across Java/AI/developer conferences, ranks them by relevance, and maintains persistent per-CFP state (sent / dismissed / remind) across sessions so the same conference is never surfaced twice.

Per-chat overlay tile. Install via NanoClaw's `containerConfig.additionalTiles` mechanism.

## Tessl overlay capabilities

1. **Multi-source discovery** — Sessionize speaker API, `developers.events`, `javaconferences.org`, plus targeted web search for gaps in interactive checks
2. **Source-aware verification** — Sessionize is authority for Sessionize-sourced entries; non-Sessionize feeds are deadline-of-record; batched re-verification per run
3. **AI relevance analysis** — tiered routing (javaconferences.org auto-approve, blocklist, then AI judgement against the user's speaking topics and relevance criteria)
4. **Persistent state** — `sent` / `dismissed` / `remind` / `approved` / `conflict` status per CFP in `cfp-state.json`, immutable once the user acts on an entry
5. **Travel-conflict detection** — cross-checks CFP conference dates against the trip schedule and flags overlaps
6. **Priority-interest tagging** — deterministic prefilter plus AI arbitration against an owner-defined priority list

The format-independent submissions ledger records evidenced per-event/talk facts, retains unknown coverage and answers inclusive date-overlap queries. Bounded Sessionize rendered-node and maintained Gmail adapters retain actual source identities, unknown formats and incomplete coverage; no exhaustive collection or native acceptance is claimed.

## Installation

### ACR discovery package

Once an ACR release is available, install it in an ACR-managed checkout with:

```sh
acr install github:jbaruch/nanoclaw-conferences
```

ACR ships only the [public CFP discovery skill](acr/skills/check-cfps/SKILL.md).
It requires public web access from the host and uses only caller-supplied
preferences. It does not use the NanoClaw CFP state, private profile, or
Sessionize credentials. Proposal submission, conference follow-ups, and the
nightly sync remain Tessl-only. Installing via ACR does not replace a running
NanoClaw overlay.

The staged cadence precheck lives with the Tessl `check-cfps` discovery
backend. The existing `nightly-cfp-sync` entry point runs it under the same
schedule, cursor and watchdog contract. No new cadence is registered.
The owner workflow, including account actions, remains on the existing
Tessl routes until the private cutover is ready.

### Legacy Tessl overlay

```
tessl install jbaruch/nanoclaw-conferences
```

For existing NanoClaw overlay consumers, add to a chat's overlay tile list via `update_group_config`:

```
additionalTiles: ["nanoclaw-conferences"]
```

Load the overlay at the **main or trusted** tier — the skill reads `/workspace/trusted/user_professional.md` for the user's speaking topics.

## Required environment

The CFP pipeline calls the Sessionize universal API deterministically from its own scripts (so the large responses never enter the agent's context — see jbaruch/nanoclaw-conferences#7/#9), which needs two host-injected keys in the container environment:

| Variable | Used by | Sent as |
|----------|---------|---------|
| `SESSIONIZE_SPEAKER_KEY` | `discover-open-cfps.py` (Step 2) | `X-API-KEY` header to `.../open-cfps` |
| `SESSIONIZE_EVENT_API_KEY` | `verify-sessionize.py` (Step 5) | `X-API-KEY` header to `.../event?slug=` |

`SESSIONIZE_API_BASE` optionally overrides the `https://sessionize.com/api/universal` base (tests / proxying). The plugin reads keys from the injected environment and bundles no secret of its own. Public JSON feeds supply additional candidates. Interactive checks can use web research and the host `fetch_markdown` tool.

Scheduled syncs use the feed and Sessionize scripts throughout discovery, verification, relevance analysis, and travel checks. They do not discover web-only candidates or research missing metadata. Ambiguous Sessionize topics retain the lean-relevant policy; non-Sessionize candidates without enough topic evidence produce a notice. New uncertain candidates remain unsaved and eligible for later discovery; existing relevance decisions are preserved. Unknown exact conference dates carry a travel-check warning. State writes and the evidence-gated nightly cursor complete in the same invocation.

## Runtime data

The skill reads and writes files under the shared `/workspace/group/` mount:

| File | Access | Owner |
|------|--------|-------|
| `cfp-state.json` | read+write | this plugin (schema-versioned, owner-migrated) |
| `cfp-suppressed-today.json` | write | this plugin |
| `cfp-priorities.json` | read | owner-managed |
| `cfp-geo-policy.json` | read | owner-managed |
| `RELEVANCE-CRITERIA.md` | read | owner-managed |
| `travel-schedule.json` | read | written by `nanoclaw-admin`'s `nightly-external-sync` (co-loaded) |
| `user_professional.md` | read (`/workspace/trusted/`) | owner-managed |

Reads of admin-owned files resolve because admin co-loads with this overlay in the same chat via the shared mount; each is optional and degrades gracefully when absent.

## Rules

| Rule | Description |
|---|---|

## Skills

| Skill | Description |
|-------|-------------|
| [conference-followups](skills/conference-followups/SKILL.md) | From Baruch's list of people met at a conference, find real addresses, draft one email each in his voice and post each as a one-tap «Отправить» card; calendar holds only for agreed meetings. |
| [check-cfps](skills/check-cfps/SKILL.md) | Finds open CFPs relevant to the user across Java/AI/developer conferences and maintains persistent CFP state (sent/dismissed/remind) in `cfp-state.json`. Use when the user asks about upcoming conferences, call for papers, speaking opportunities, CFP deadlines, or where to submit a talk proposal. |
| [nightly-cfp-sync](skills/nightly-cfp-sync/SKILL.md) | Cadence wrapper (cron `30 6`, precheck-gated by a filesystem cadence cursor) that runs `check-cfps` on a schedule, consumes the CFP list internally, and surfaces verification failures or missing-topic-evidence notices. Emits the observable-silence cursor marker the silent-success watchdog reads. |

## Skill scripts

The skill bundle includes deterministic scripts the agent invokes from the SKILL.md steps:

- `scripts/check-cfps-fetch.py` — fetches + filters CFPs from the public feeds, applies the source-list and blocklist
- `scripts/discover-open-cfps.py` — Step 2 deterministic Sessionize open-CFP discovery via the speaker API (candidate shape and filter rules in its docstring)
- `scripts/prepare-sessionize-batch.py` — routes entries by effective source and derives Sessionize slugs for a single batched verification call
- `scripts/apply-sessionize-results.py` — joins batched Sessionize results back to entries and emits per-entry verdicts
- `scripts/verify-sessionize.py` — Step 5 verification driver: collapses prepare → live universal-API round-trip → apply into one invocation and writes the `verify-evidence.json` marker
- `scripts/backfill-source.py` — infers a missing `source` from the `cfp_url` host
- `scripts/backfill-name.py` — derives a fallback `name` for nameless records from the slug or `cfp_url`
- `scripts/expire-cfps.py` — expires stale non-Sessionize `open`/`approved` entries whose deadline passed
- `scripts/match-priorities.py` — deterministic priority-interest prefilter
- `scripts/geo-gate.py` — Step 6 travel-policy gate over `cfp-geo-policy.json`, run before Tier 1 on every source (country resolution and verdicts in its docstring)
- `scripts/dedup-by-url.py` — collapses entries whose `cfp_url` normalises to the same host+path, preserving the highest-priority source attribution and inheriting missing metadata from dropped copies
- `scripts/commit-state.py` — lock-owning committer for the Step 8 working-set write (the agent never writes `cfp-state.json` directly)
- `scripts/update-travel-warnings.py` — applies exact-date warning updates to the final working set from the agent's date-availability judgments before commit
- `scripts/stamp-schema-version.py` — owner-side `schema_version` stamper for `cfp-state.json`
- `scripts/stamp-last-checked.py` — evidence-gated single writer of the `_last_checked` freshness heartbeat (exit 3 = verification not evidenced)
- `scripts/run-state.py` — per-run checkpoint store for resumable runs (`begin`/`save`/`load`/`invalidate`/`done`; schema in `references/run-state.md`)
- `scripts/audit-sessionize-key-drift.py` — reports Sessionize slug drift in stored state
- `scripts/state_lock.py` — shared advisory-flock module (not a CLI) that serialises every `cfp-state.json` mutator's read-modify-write

The `nightly-cfp-sync` cadence wrapper carries its own scripts:

- `scripts/precheck-nightly-cfp-sync.py` — fire-time precheck that gates wake-ups by the cadence cursor
- `scripts/stamp-cursor.py` — advances the `nightly-cfp-sync-cursor.json` success cursor, gated on this run's verification heartbeat (`--since` run-start input; predicate in the script); refuses (exit 3) on a run that skipped verification so the cadence retries instead of resting on an unverified pass

## Publishing

Pushes to `main` and manual runs with `publish_acr` left off use the existing
Tessl publisher. To publish to ACR, first merge the desired
[`agent-plugin.yaml`](agent-plugin.yaml) version and discovery skill to `main`.
Then run [Review & Publish Plugin](.github/workflows/publish.yml) from the
`main` branch with `publish_acr` enabled. That run publishes only to ACR,
using the commit selected by the dispatch. A branch or tag other than
`refs/heads/main` is rejected.

ACR uses the explicit manifest version and never moves an existing version tag.
If a release fails after tagging, rerun the original workflow run to retry the
same commit and version. A new dispatch selects the then-current commit on
`main`. Local `acr validate . --json` lists the selected files without
publishing anything.

## Dependency updates

[Renovate](https://github.com/jbaruch/nanoclaw-conferences/blob/main/renovate.json)
is this repository's only dependency scanner. Its native
[pip requirements](https://docs.renovatebot.com/modules/manager/pip_requirements/)
and [GitHub Actions](https://docs.renovatebot.com/modules/manager/github-actions/)
managers cover `requirements-dev.txt` and `.github/workflows/`.

The SHA-pinned reusable workflow in [publish.yml](.github/workflows/publish.yml)
keeps an inline `# main` comment so Renovate can renew its digest against that
branch. Preserve the branch/tag comment when changing a SHA pin; Renovate
[disables bare SHA references](https://docs.renovatebot.com/modules/manager/github-actions/#digest-pinning-and-updating).

Renovate runs in full mode. Regular update PRs are scheduled before 06:00 UTC on
Mondays, with at most five open at a time. Minor, patch and digest updates share one PR.
Commits use `chore(deps)`.

When GitHub vulnerability alerts and Renovate's access to them are enabled,
[security PRs](https://docs.renovatebot.com/configuration-options/#vulnerabilityalerts)
bypass this schedule and have a separate, unlimited concurrent PR budget by default.

Before relying on automatic updates:

- Grant the [Mend Renovate GitHub App](https://github.com/apps/renovate) access to
  `jbaruch/nanoclaw-conferences` ([installation instructions](https://docs.renovatebot.com/getting-started/installing-onboarding/#repository-installation)).
- Confirm automatic processing is enabled in the [Mend dashboard](https://developer.mend.io/)
  and check the repository's job logs for configuration or dependency lookup errors
  ([job scheduling](https://docs.renovatebot.com/mend-hosted/job-scheduling/)).
- Keep `FLEET_DISPATCH_TOKEN` configured in
  [Actions secrets](https://github.com/jbaruch/nanoclaw-conferences/settings/secrets/actions)
  with Actions read/write access to `jbaruch/coding-policy`, as required by
  [review-trigger.yml](.github/workflows/review-trigger.yml). Same-repository Renovate
  PRs enter this review path: it passes the repository name, PR number and base ref
  to the fleet review workflow. Keep `TESSL_TOKEN` configured for the
  [publish workflow](.github/workflows/publish.yml).

Validate configuration changes from the repository root using the
[Renovate configuration validator](https://docs.renovatebot.com/config-validation/):

```sh
npx --yes --package renovate@44.251.0 -- renovate-config-validator
test ! -e .github/dependabot.yml
```

Renew the validator pin quarterly: choose an exact version from
[Renovate releases](https://github.com/renovatebot/renovate/releases), update the
command above, and rerun it.

These checks validate local configuration. After activation, verify a scheduled
Renovate run and its update PRs in the Mend job logs and GitHub, including renewal
of the publish workflow pin. The [fleet acceptance issue](https://github.com/jbaruch/nanoclaw/issues/1433)
defines the required settings and ecosystem coverage.

## Status

- **V1.1** — adds the `nightly-cfp-sync` cadence wrapper alongside `check-cfps`, so the plugin owns both the user-driven CFP lookup and its scheduled refresh (mirrors `nanoclaw-flight-assist` bundling its `sync-tripit` cadence driver with `check-travel-bookings`). The wrapper materialises one `scheduled_tasks` row in chats that load this overlay.
- **V1** — migrated `check-cfps` from `nanoclaw-admin` as a standalone per-chat overlay tile. Full multi-source discovery, source-aware Sessionize verification, AI relevance routing, persistent state with owner-side schema migration, travel-conflict detection, and priority-interest tagging.

See [CHANGELOG.md](CHANGELOG.md) for version history.

## Development dependencies

`tessl.json` declares this repo's dev-time plugin dependencies.

- Every `jbaruch/*` dependency floats at `latest` (Runtime-Managed Manifest Carve-Out, `jbaruch/coding-policy: dependency-management`).
- `finsi/codex-review` is third-party and pins. No dependency scanner covers the tessl ecosystem. Renewal cadence: quarterly — run `tessl outdated` and bump the pin in its own commit.
