# ADR-0007: Health class scheme stored as data

Status: Accepted.

Context: see TRD section 14, ADR-007.

Decision: class boundaries live in database tables with one active scheme. The 5-class scheme of Pix2Pix V4 is active. The 4-class scheme from the PA files is kept for comparison only.

Consequences:
- Model, website and threshold bar use the same 5 classes.
- Changing the scheme is a data change in the admin screen, not a deploy.
- Thesis chapters must match the 5 classes.
