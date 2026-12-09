# ADR-0003: Model serving format

Status: Accepted (PyTorch CPU); ONNX optional.

Context: see TRD section 14, ADR-003.

Decision: serve the Pix2Pix V4 generator with PyTorch on CPU inside the worker, using the same inference module as the evaluation notebook. ONNX is adopted only if it is measurably faster and passes a parity check (max abs difference under 1e-3 NDVI).

Consequences:
- One code path for thesis results and the website.
- A larger container image (about 1 to 2 GB), acceptable on one VM.
- Checkpoints stay out of git; the runbook covers copying and replacing them.
