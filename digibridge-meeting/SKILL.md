---
name: digibridge-meeting
description: >-
  Arrange DigiBridge internal meetings: resolve attendees, send one native weekly
  repeat invitation for recurring meetings, and use managed rolling reservations
  only when a physical meeting room is needed. Use for meeting invitations, weekly
  schedules, room booking, reservation status and cancellation requests. Read this
  skill before sending invitations or reserving rooms; never split a recurring
  invitation into separate emails per occurrence.
---

# DigiBridge Meeting

Resolve the meeting intent and identities first, then choose the workflow below.
Read [meeting-playbook.md](references/meeting-playbook.md) for repeat fields,
managed plan execution, partial outcomes, retries and cancellation.

## Sources and identity

- Read `/root/.openclaw/workspace/data/contact_map.json` for confirmed names,
  sender IDs, aliases and emails, then `project_context_map.json` for relevant
  chat/project patterns. Read only the relevant people and context.
- “我 / 我自己 / self” means the current message sender, never a global alias or
  the application's sending mailbox. Never put a response's `sender_email` in
  the attendee list unless it independently matches an explicitly requested person.
- Prefer confirmed company email addresses. Directory tools can help identify a
  person, but `list_employees` does not supply email addresses; resolve the email
  from the contact map or ask. Never construct emails from name patterns.
- Resolve a room's numeric ID with room tools and the booker's actual WeCom
  userid with confirmed identity data; an email or display name is not a userid.
- Ask when required details are missing or an available option changes the
  agreed time, attendees, or room constraints. Reuse confirmed details. A reply
  like “可以”, “就这样”, or “go” to a proposed plan authorizes all the steps
  proposed for that plan, including room booking and the invitation. Execute
  those steps in the same turn.

## Workflow selection

| User intent | Tool / behavior |
|---|---|
| Single calendar invitation, no physical room | `send_schedule_email`, omit `repeat` |
| Weekly recurring invitation, no physical room | `send_schedule_email` with native `repeat`; one invitation for the whole series, no managed plan or worker |
| Invitation plus a room for a single meeting or a series on the same weekday each week | `create_managed_meeting`; sends one invitation and manages room bookings separately |
| Several specified dates in the same Monday–Sunday week, same time and room, all within the booking window | Book each date with `book_meeting_room`, then send one bounded `send_schedule_email` series using the selected weekdays |
| Single invitation with an approved mid-meeting room change | Book each segment with `book_meeting_room`, then send one `send_schedule_email` covering the full meeting |
| Standalone single room booking without invitations | `book_meeting_room` after checking availability; preserve `booking_id` |
| Single Tencent Meeting invitation | `send_meeting_email` with confirmed `meeting_admin_userid` |

The public repeat model currently supports weekly recurrence. Never simulate
unsupported monthly/yearly rules or recurring Tencent Meeting invites with a
batch of single invitations. Explain the current tool limitation and ask about
an acceptable supported alternative or client-side creation.

## Timing and rooms

- Default to Beijing Time / `Asia/Shanghai` unless the user specifies otherwise.
  Resolve relative dates against the current runtime date. Use executable date
  arithmetic to calculate timestamps, weekdays and repeat end boundaries;
  never compute Unix timestamps mentally or reuse old transcript timestamps.
- Confirm first occurrence, duration and inclusive repeat end date/count. Do not
  silently choose “a few months” or an unbounded series when the end is unclear.
- A required physical room comes from the user's request or confirmed in-office
  context, not merely from the fact that coworkers are attending.
- `location` is the text shown in the invitation. Reserve rooms through the
  booking tools. Use the workflow table to choose the booking method.
- Never additionally call `send_schedule_email` or `book_meeting_room` for a
  managed series. That duplicates invites/reservations. Never keep a manual
  month-long loop or rely on chat memory for later room bookings.
- If the managed worker is unavailable, report the failure. Do not switch to
  separate invitation emails or claim future rooms will be booked automatically.

## Several meeting dates in the same week

- When the user requests both rooms and an invitation, check the requested
  dates and confirm the same room is available for all of them. If the dates,
  attendees, and room requirements are resolved, execute both parts in the same
  turn. Book each required date with `book_meeting_room` and keep each booking ID.
- After confirming all bookings, send one `send_schedule_email` using the first
  occurrence, `repeat_type=1`, `repeat_interval=1`, the exact ISO weekdays in
  `repeat_day_of_week`, and `repeat_until` at the end of the last requested local
  day. For Tuesday through Friday, use `[2, 3, 4, 5]`. Verify the generated dates
  match the request. This covers the selected dates using the weekly API rule.
- If a booking is missing, hold the invitation unless the user explicitly asks
  to send it first. Report confirmed and unresolved dates. In follow-ups verify
  existing bookings and invitation status before retrying either operation.

## One meeting with a room change

- Once the user confirms the switch plan, recheck availability and reserve each
  approved room for its own segment. Keep each `booking_id`. The room API rounds
  to 30-minute slots, so check that the actual slots cover the promised times.
- After every segment is confirmed, send one invitation for the full meeting.
  Put the confirmed room and time for each segment in the invitation. A
  one-off room switch uses the standalone booking tools and a single invite.
- If a segment becomes unavailable, try an alternative already authorized by
  the user. If the plan cannot be completed, report the exact failed and booked
  segments and ask only about the remaining decision. Check an unknown booking
  result before retrying to avoid duplicate reservations. Hold the invitation
  while any required room is unresolved, unless the user specifically wants
  the invitation sent before rooms are confirmed.
- If the invitation was already sent, complete missing authorized bookings and
  report the actual locations. A room follow-up does not trigger a second invite.

## Results, changes and durable context

- Treat invitation and room outcomes independently. Describe a native repeat
  invitation as sent only when confirmed; list which room dates are booked,
  pending the booking window, conflicting, failed or unknown. `complete=false`
  must not become “all meetings and rooms arranged”.
- Query a managed plan for status; retain its `plan_id` and use the original
  message ID as `request_id` for creation retries. Do not recreate the plan or
  resend the invitation to fix room failures.
- Cancellation of the plan stops future booking work and attempts known room
  cancellations. It does not cancel the already-sent calendar invitation with
  current tooling. Disclose exactly which parts were cancelled.
- Preserve useful confirmed project/attendee/room preferences in
  `project_context_map.json`; this is not a reservation ledger. See
  [project-context-schema.md](references/project-context-schema.md) when updating
  that structure. Actual booking states belong to the meeting service's store.
- Credentials belong to server runtime configuration. Do not request, read into
  chat, copy into the skill, or print API keys, application secrets or tokens.
