# ADR-0004: Image formats in v1

Status: Accepted.

Context: see TRD section 14, ADR-004.

Decision: single photos are 8-bit JPEG only. Orthomosaics are GeoTIFF (RGB or real NDVI). DNG/RAW is deferred.

Consequences:
- Matches the training data and keeps preprocessing consistent.
- PRD FR-006 reads JPEG + GeoTIFF in v1.
- A PNG or RAW upload is refused with an Indonesian message.
