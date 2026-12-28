---
name: conference-followups
description: >
  Follow up with people the owner met at a conference: from their list of names and
  conversation notes (text or voice), find each person's real address, draft one
  short email each in the owner's voice, and post each as a one-tap «Отправить» card;
  offer a calendar hold only where a meeting was actually agreed. Use for
  "follow up with people I met", "conference contacts", or a post-event list.
---

# Conference Follow-ups

Process steps in order. Do not skip ahead. Main only. Nothing is sent without the owner's tap on that email's card.

For each typed Skill call, substitute the registered name for the indicated skill from its provider: `ask-my-data` from `jbaruch/nanoclaw-admin`, `blog-writer` from `jbaruch/blog-writer`. Use the name listed by the running agent. Report an unavailable skill.

Resolve `HEARTBEAT_ROOT` to the directory containing the registered heartbeat skill from `jbaruch/nanoclaw-admin`.

## Step 1 — Ground the list

From the owner's message or voice transcript, take the conference (name and the date it started) and each person with what they talked about. Use only what the owner provided: no invented people, addresses, promises or meetings. If the conference, its date or a person is unclear, ask the owner one question and finish here. Otherwise proceed immediately to Step 2.

## Step 2 — Find each address

- An address the owner gave comes first.
- Otherwise look for earlier mail with that person through `Skill(skill: "<registered ask-my-data name>")`, or read the conference's Sessionize speaker profile.
- Never build an address from a name, an employer's domain or someone else's profile.
- Ask the owner about an ambiguous match.

People without an address stay unsent; list them at the end. With nobody left to write to, go to Step 5; otherwise proceed immediately to Step 3.

## Step 3 — Draft one email per person

Draft one short plain-text email per person: the conference, what you talked about, and the follow-up they agreed to, nothing more. Run it through `Skill(skill: "<registered blog-writer name>")` to match the owner's voice while preserving the draft's language and facts. Proceed immediately to Step 4.

## Step 4 — Post one approval card per recipient

Post each with `mcp__nanoclaw__send_message`. The text is exactly the host's template, with one button:

```text
✉️ Письмо для <address>
Тема: <subject>

<body>
```

`buttons: [[{"label": "Отправить", "action": "gmail.send.v1", "payload": {"schema_version": 1, "to": "<address>", "subject": "<subject>", "body": "<body>"}}]]`

The host refuses a card whose text differs from the payload, more than one recipient, or a display name; fix what it names and post again. The host sends on the owner's tap, whenever it comes, and edits the card with the result. To change a draft, post a new card. Proceed immediately to Step 5.

## Step 5 — Offer calendar holds

Only for a meeting the list actually agreed, with a known time and duration: ask the owner with one `owner.answer.v1` card whether to hold it («Поставить» / «Не надо»). On «Поставить», read `skills/heartbeat/references/google-main-writes.md` from the admin plugin at `${HEARTBEAT_ROOT}/references/google-main-writes.md` and follow its `## Requested calendar event`. Create a private hold on the owner's primary calendar with no attendees. Do not copy the recipient's address or email body into the event. Use the person's position in the original Step 1 list as the stable event ordinal, even if some people were skipped for email. Reuse the same request identity on retry.

Offer an agreed hold independently of email. Do not wait for an email tap, and do not skip the hold when no email address was found. The calendar approval authorizes only the hold. The email approval authorizes only that email. No agreed meeting, no hold. Finish here.
