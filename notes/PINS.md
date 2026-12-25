# Version and source pins

Exact dependency versions, plugin references, uv tool receipts and corpus revisions are pins.
The `version pins` gate requires each pin to match a row here with a non-empty reason.
A row whose pin no longer exists also fails, so old reasons cannot linger.

| Pin | Where | Reason |
| --- | --- | --- |
| google/fleurs@70bb2e84b976b7e960aa89f1c648e09c59f894dd | scripts/config/benchmarks/language_corpus.json | The revision and member paths stay fixed together so a run compares the same audio after the dataset moves. |
