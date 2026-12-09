# ADR-0006: Amateur and Professional modes

Status: Accepted (confirmed by Devan, 2026-12-07).

Context: see TRD section 14, ADR-006.

Decision: the mode is a display preference (`users.ui_mode`) that every user can switch at any time. It is not the profile Role (ADR-0009) and neither is a permission. Both modes see the same data; Amateur shows plain labels and colours, Professional adds NDVI ranges, the threshold bar, metadata and the synthetic-NDVI disclaimer.

Consequences:
- No farmer category, role and mode overlap, and no admin tier verification.
- Tests must not tie any permission to `ui_mode`.
