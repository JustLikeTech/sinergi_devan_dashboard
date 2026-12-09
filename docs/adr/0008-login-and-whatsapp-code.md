# ADR-0008: Login with username, and a WhatsApp code for Mitra Industri

Status: Accepted (2026-12-07). Replaces "optional MFA dropped" and "no phone number" from v0.3.

Context: see TRD section 14, ADR-008.

Decision: farmers log in with username and password and register without email or phone. Mitra Industri log in in two steps: email and password, then a 6-digit code by WhatsApp (5 minutes), with email as fallback and a 30-day trusted device. The provider sits behind a `MessageSender` interface.

Consequences:
- Farmers face no extra step and give less personal data, but need admin or group-leader help to reset a forgotten password.
- A phone number is required personal data for Mitra Industri.
- A delivery failure path (email fallback, admin help) is needed. Local development and tests use the console sender.
