# ADR-0012: No existence oracle

Status: Accepted (M6, 2026-12)

Context: an attacker who can tell "not yours" from "does not exist" can probe ids, usernames and phone numbers. Fixed in M6.3 and M6.8.

Decision:
- A non-owner gets the same 404, with the same status and `detail`, as for a missing row. This covers analyses, batches, batch PATCH, images, orthomosaics, queue routes, drift and compare.
- An admin can still read another user's data; each read is written to the audit log and returns 200. An admin write is still 403.
- Forgot-password answers with one body for every identifier (`FORGOT_DETAIL` in `app/api/auth.py`): known, unknown, unverified or no contact. The masked contact is no longer shown. The page tells the user to check WhatsApp or email, or ask the admin or group leader.
- Login already returns one body for a wrong password and an unknown account.

Timing residual: a real send (WhatsApp or SMTP) takes longer than the answer for an unknown account, so a careful attacker can still measure the difference. The per-identifier rate limit makes this slow, but does not remove it. Fixing it would need the send to run in the background for every request. This is accepted for v1.

Consequences:
- Support staff cannot tell "not yours" from "gone" without admin rights.
- Users no longer see where the code was sent.
