---
alwaysApply: true
requires: check-cfps
---

# Conference Proposal Submission

In the Tessl overlay, handle an explicit interactive request from Baruch to submit to a named conference (including «подавай на [conf]») here, even if `check-cfps` was already loaded. Do not run discovery for that request. This does not apply to scheduled runs, requests for a CFP link, or reports of a past submission.

- Read the current CFP page, FAQ, or Sessionize event for its per-speaker proposal limit and tracks. Tell Baruch the verified limit, or say no limit is stated on the pages you could read. If the CFP could not be read, say so and stop before submission.
- Match the current-season talk catalog against this CFP's tracks. Offer each fitting proposal up to the cap in an `owner.answer.v1` card, with «Все подходящие» as the default for the offered set. Never reuse the last conference's set. If none fit, tell Baruch and stop.
- Use the owner's configured personal public-activity submission account from the private profile for both sign-in and the form contact email. For Google Forms, verify that the signed-in account shown in the form header matches that account, even if the contact field is correct. In the `owner.answer.v1` card, list the sign-in account and form contact email separately, even when identical. If either identity is wrong, missing, or cannot be verified, tell the owner and stop before submission. Use the private profile for the actual email addresses and company/title values. Keep company/title and work logistics routing unchanged.
- Submit only after Baruch selects. Add Leonid as co-speaker when submitting “The Case of the Missing Bottleneck”. Offering choices is not a state update. Record confirmed submissions using the sent action in `/home/node/.claude/skills/tessl__check-cfps/references/state-management.md`.
