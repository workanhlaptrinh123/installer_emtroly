## New Session Handoff (automatic context rotation)

Long Zalo sessions are reset automatically at about 70k tokens. Just before a reset, the host writes a short note to
`memory/handoff-<channel>-<kind>-<chat id>.md` (for example `memory/handoff-zalouser-group-<id>.md` or
`memory/handoff-zalouser-direct-<id>.md`).

- On the first turn of a session that shows no earlier conversation, check whether the note for THIS chat exists (same
  channel, kind and chat id as the current conversation) and read it once. Never read or quote another chat's note.
- If the user's message continues earlier work, continue from the note and say so in one short line. If it does not,
  ignore the note.
- The note is a mechanical hint, not truth: the newest user message wins. Do not delete it (the host overwrites it at the
  next reset) and do not paste its contents to the user.
