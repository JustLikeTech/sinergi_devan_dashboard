# ADR-0010: Cookie consent

Status: Accepted.

Context: see TRD section 14, ADR-010.

Decision: a first-party consent cookie plus the `cookie_consents` table for logged-in users. Four categories, Strictly Necessary always on. Non-essential scripts load only after consent. "Tolak Non-Esensial" is as easy as "Terima Semua".

Consequences:
- v1 runs with necessary cookies only unless analytics is added.
- The banner and the cookie page are ready if that changes.
