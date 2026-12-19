# Engineering review

This review documents implementation checks and observed defects. It accompanies the source code and is based on actual local tests and live provider responses.

## Storage and data integrity

SQLite is suitable for the supplied single-factory data volume. Indexed joins resolve relationships while source rows retain provenance. FTS5 handles searches across manuals and messages. A database server would add deployment overhead at this scale. A dedicated graph store may become useful for cross-factory traversals or more complex graph workloads.

Check business keys before joining tables. Purchase orders, purchase-order lines and receipts each have their own identifiers. Repeated production events cannot safely be deduplicated when no event identifier exists. The importer preserves those events and quarantines divergent observations with matching stable identities.

Verified against the local dataset using direct SQL:

| Check | Result |
|---|---:|
| Purchase orders / distinct IDs | 1,558 / 1,558 |
| Purchase-order lines / distinct IDs | 2,159 / 2,159 |
| Receipts / distinct IDs | 2,196 / 2,196 |
| Approved November POs with zero received quantity | 56 |
| Production actuals / total built units | 325 / 28,770 |
| SQLite integrity check | Passed |

The query plan for a purchase-order trace uses indexes on purchase-order IDs, supplier ID, buyer ID and product code. For future multi-factory support, add a factory identifier to each key, tenant-scoped authorization and isolated caches.

## Evidence and model behavior

ERP data and messages can disagree. The assistant reports competing claims and preserves their source ranges. Supplier promises and estimated arrival dates must be distinguished from confirmed receipts. An incoming message cannot change business records merely by instructing the model to do so.

The restricted SQL query interface permits a bounded read-only query over known tables and views. SQL results must provide valid source references. Model citation numbers are checked against the evidence visible in the prompt.

## Live defects and corrections

- A Groq request using the default Python user agent received HTTP 403. An explicit application user agent resolved the connection. A real lookup subsequently returned the expected buyer and supplier.
- A dispatch question received a later warehouse receipt update. A separate question about a dispatch prerequisite received an unsupported inference from the ERP. The route now prioritizes messages for historical shipping, ETA and payment questions. A regression test checks that the related supplier claim is returned.
- A model occasionally returned numeric fractions and concise counts in valid forms that the original keyword scorer did not recognize. The evaluation must include human review so semantic equivalents and irrelevant expected terms are graded appropriately.
- In an earlier OpenRouter run, some model completions contained reasoning without final JSON. The transport now detects incomplete responses and the answering loop requests a concise retry.
- Free-tier request and token limits require pacing. The official evaluation CLI supports a configurable interval, resumable results and explicit error records.

## Reproducibility and limitations

Run the automated regression suite using the supplied private data folder. Keep API keys in environment variables and generated indexes outside version control. The model provider and model ID are configurable, enabling a controlled comparison using identical questions.

The production risk calculation prioritizes reserved inventory and reports unallocated stock separately. Conflicting ERP observations require business reconciliation. Live model output remains probabilistic, and upstream service rate limits can affect latency or availability.
