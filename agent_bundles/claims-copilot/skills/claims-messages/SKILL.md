---
name: claims-messages
description: Draft a user-requested claim letter or SMS from the matching template after intake_and_route has already routed the entry.
---

Load this skill only after `intake_and_route` has already routed the entry, or when the same conversation already has `letter_facts` from that route.

Read the matching file under `templates/`. Preserve compliance and legal clauses verbatim. Fill `{{placeholders}}` only from `letter_facts` or `routing_summary`. Do not invent contact info, dates, or amounts. If a value is missing, leave a marked blank rather than guessing.

Save a letter with `save_entry_artifact`, `artifact_type` `letter`, and `user_requested` true. Save an SMS with `artifact_type` `sms`. Display the complete drafted message in chat: channel, recipient, subject if email, and full body.

Call `send_email_message` or `send_sms_message` only when a real recipient email or phone is known. Do not send to a placeholder.
