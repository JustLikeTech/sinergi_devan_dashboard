# ADR-0002: Upload protocol

Status: Accepted for v1 (plain multipart); resumable upload is a Should item.

Context: see TRD section 14, ADR-002.

Decision: plain multipart upload with progress and retry. The original bytes are sent with no browser re-encoding. Add chunked resumable upload only if tests show failures on slow links.

Consequences:
- Simple to build and test.
- A dropped connection restarts the file; the page says "Coba Lagi".
- Metadata is always preserved. Limits: 30 MB per JPEG, 1 GB per GeoTIFF, 50 files per batch.
