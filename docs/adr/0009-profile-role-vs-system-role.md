# ADR-0009: Profile Role separate from system role and display mode

Status: Accepted (2026-12-07).

Context: see TRD section 14, ADR-009.

Decision: `users.user_type` (petani, kelompok_tani, mitra_industri) says who the user is. `users.role` (user, admin) controls permissions. `users.ui_mode` controls detail. Mitra Industri needs company name, email and WhatsApp phone. Group membership comes from `farmer_group_members`, not from the label.

Consequences:
- Reports and the admin list can filter by `user_type`.
- No permission logic depends on `user_type` in v1.
