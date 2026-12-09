# ADR-0005: Missing-metadata fallback

Status: Accepted.

Context: see TRD section 14, ADR-005.

Decision: never block an upload for missing metadata. Run Pix2Pix and show the percentage per class. Warn in Indonesian that hectares and map placement need the original file, and offer three ways to get an area: pick a field, draw a polygon, or type the area. The `area_source` column records which one was used.

Consequences:
- Amateur users never hit a dead end.
- Professional users can see how each hectare figure was derived; user-estimated areas are labelled as such.
