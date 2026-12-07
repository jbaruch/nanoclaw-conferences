# X conference evidence boundary (Conferences #92)

Admin's mainline `social.py x-poll --scheduled` returns
`{candidates, unavailable, discovery}` to its Socials caller. The candidates
are pending X engagement items and can include inbound DMs. `discovery`
reports status and includes the occurrence when available. Poll stdout is not
a Socials-to-Conferences handoff. `x-read URL` reads a known pointer and can
queue it in Socials. It is not a read-only conference feed.

The earlier Admin proposal (`6cb0705f`) used hydrated posts and `discovery`
metadata. The current Admin publisher uses a schema-1 rolling snapshot at
`/workspace/group/state/social/x-conference-evidence.json` with only
`schema_version` and `entries`. The post-Step-5 receiver consumes this existing public
snapshot when it is readable in the current workspace. The integration does
not deliver the file or change its producer. The [Admin owner contract](https://github.com/jbaruch/nanoclaw-admin/blob/27ff39c0/skills/social/state-schema.md)
allows this read-only consumer in its own group (Admin 0.6.368). The snapshot does not supply
official CFP records. Do not assume the path exists, read private Socials
state, or rerun discovery to obtain evidence.

The helper below validates the public pointer snapshot on stdin. Both modes invoke it after Step 5 only when the local file is available. Missing or
unusable input is non-blocking for the CFP run.

```bash
python3 /home/node/.claude/skills/tessl__nightly-cfp-sync/scripts/prepare-x-evidence.py
```

Pass the full `{"schema_version": 1, "entries": [...]}` snapshot on stdin,
not poll stdout, reply candidates, DMs, or Grok citations. Each entry has
`id`, `author_id`, `author`, `event_url`, and `first_seen_for`. The IDs
are native decimal strings, and `author` is a handle or the exact author ID.
`event_url` must match the existing strict HTTPS Sessionize edition pattern,
`https://sessionize.com/<lowercase-slug>-20YY`, with at most one trailing
slash, removed in output. No query, fragment, port, or other path is accepted.
`first_seen_for` is a canonical Host occurrence timestamp
(`YYYY-MM-DDTHH:MM:SS.sssZ`), not the time the post was published.

- `pointers` contains advisory entries only. The helper relies on Socials
  to establish public visibility and never reopens the post.
- `invalid_rows` counts malformed rows. `out_of_window_rows` counts valid rows
  outside the retention window.
- `conflicting_ids` lists post IDs omitted due to conflicts.

See [`prepare-x-evidence.py`](../scripts/prepare-x-evidence.py) for the
`RETENTION` constant and the filtering, deduplication, and conflict handling
in `prepare`. The helper keeps no history across invocations.

The helper can exit 0 with an empty `pointers` list. Exit 0 does not confirm
that discovery ran. The snapshot carries no occurrence-level coverage outcome.
A missing, malformed, or unsupported snapshot is an input error.

After Step 5, supply `--official-urls` (possibly empty) using only original
official submission links from the freshly verified new and stored cohorts.
The Step 5 driver exposes original API links from verified decisions in
`official_submission_urls`. An independently observed original link for the
same freshly verified edition can also qualify if the API omitted the link.
A stored value, a synthesized verifier URL, or a freshness flag alone does
not qualify. The helper then returns `uncorroborated`, the distinct edition URLs
without an exact match, ignoring one trailing slash. The skill reports them
as `uncorroborated_x_leads` in the internal run report, not as CFPs or
dismissals. Without the flag the helper only validates the snapshot.

## Optional use in the CFP run

Use only the published public snapshot visible to the invocation. Any claim
about run coverage would need a separate source. Socials queue output cannot
substitute for the public snapshot.

Any independently sourced CFP record would enter the existing Step 4
candidate merge before `save candidates`. The X pointer does not enter that
pool. It can only annotate an already-selected, freshly verified CFP in
Step 9 when it matches an independently observed official submission URL
already available for that exact edition. A matching normalized verifier URL
alone does not qualify because it may be synthesized from the slug. If the
independent URL evidence is missing or ambiguous, omit the note without
another lookup. The authoritative source supplies all candidate fields and
any revised deadline.
Keep Sessionize verification, relevance, URL deduplication, and the existing
commit and freshness rules. A match adds no candidate or verification
entry. Never map an X post directly to the candidate
schema, use the X URL as `cfp_url`, or put pointers in the candidate
checkpoint or CFP state. If attribution to that edition and the official
deadline cannot be confirmed, retain evidence only. Socials publishes talk
mentions separately in `x-talk-mentions.json` using operator-owned,
independently verified delivery bindings. The morning brief is the only
consumer under the [Admin talk advisory contract](https://github.com/jbaruch/nanoclaw-admin/blob/cc24377e/skills/social/state-schema.md#same-group-x-talk-advisories).
Conferences does not read that snapshot, and talk mentions never enter CFP state.

Step 2's speaker API catalog already admits its eligible untracked records.
Matching a post to one of those records adds no candidate. Step 5's
`verify-sessionize.py` takes an existing verification cohort, not X evidence.
Its normalized event can fall back to a URL built from the requested slug
when `cfpLink` is missing, so that URL alone is not independent confirmation
of the official submission link. Do not submit a guessed slug or X-derived
placeholder to that cohort. The non-Sessionize branch trusts its source as
deadline-of-record and must not be used to bypass verification.
