# CP03-C · Semantic retrieval and citation validation

## Baseline and source review

The local parent is `be34cd2080b45c77f4ac5daa2762c4942aa6a7d8` with tree `118064f1c3507e4cfa8636fbae4195c19d463880` and migration `cp03b_001`. Its parent is `a30ca4f31cdfce9babe29ab8ae02c23e7a1224e0`. Remote main was `2348c6018919c61c0ae570e3de01360c00442dd2`. CP03 remains local.

| Severity | Finding | Correction |
| --- | --- | --- |
| High | CP03-B’s canonical chunk and vector shared a single 16-dimensional representation. A second embedding space could replace historical evidence or be accidentally compared with the first. | Keep historical chunks and receipts. Add a profile-specific 384-dimensional relation with composite source FK, fixed dimensions, norm checks and FORCE RLS. |
| High | CP03-B publications validated ingestion output, but there was no binding from a future embedding job to the complete parser, source, chunk and profile metadata of that publication. | The re-index manifest verifies the inherited receipt and includes canonical version and chunk identity, parser and chunker revisions, hashes and offline vectors. The embedding job binds the target profile and commits all units and its receipt together. |
| Medium | CP03-B’s approximate chunk budget could not enforce a genuine tokenizer’s 512-token input limit. | Count with the pinned tokenizer including prefixes and special tokens. Subdivide long canonical chunks without dropping characters and store the mapping back to their offsets. |

Publication and withdrawal already take the same organization lock in CP03-B. Retrieval uses that lock for final authorization and visibility. The parser’s existing disconnected service and storage boundary remain in place. [CP03-B qualification](CP03-B.md)

## Model, artifact and provider contract

Multilingual E5-small is the primary candidate because the checkpoint includes English and Persian. The English BGE-small alternative has a similar vector dimension and token limit. Both model cards report MIT terms. Only E5 artifacts were downloaded. The upstream FP32 ONNX export uses the CPU execution provider and avoids an instruction-set-specific quantized export. [E5 model card](https://huggingface.co/intfloat/multilingual-e5-small) · [BGE model card](https://huggingface.co/BAAI/bge-small-en-v1.5) · [ONNX Runtime](https://onnxruntime.ai/docs/get-started/with-python.html)

Immutable revision `614241f622f53c4eeff9890bdc4f31cfecc418b3` supplies exactly two files:

| Upstream path | Bytes | SHA-256 |
| --- | ---: | --- |
| `onnx/model.onnx` | 470,268,510 | `ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665` |
| `onnx/tokenizer.json` | 17,082,730 | `0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39` |

The optional locked group pins ONNX Runtime 1.26.0, Tokenizers 0.22.2 and NumPy 2.4.4. Startup checks sizes, SHA-256, runtime identity and actual export input/output names. The isolated service receives a bounded query or passage batch and an internal profile ID. It uses no credentials, no database access and no network interface outside loopback. It runs one model with two threads, at most four sequences per tensor batch, a seven-second request alarm, a 90-second startup alarm and an 1,800 MiB cgroup cap. Qualification requires 2,400 MiB free before launch and stops sending inference work below 1,500 MiB free.

`e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3` is derived from the canonical contract containing provider, repository, revision, hashes, tokenizer, runtime, pooling, prefixes, normalization, distance, dimension, quantization and input limits. E5 encodes `query: ` and `passage: ` separately, pools the final hidden state with the attention mask, and L2-normalizes to float32. Padding positions contribute nothing. A long passage is split at whitespace where practical or at a Unicode code point boundary. Every piece retains its full contiguous source span. Vectors are checked for dimension, finite values and unit norm. `offline-sha256-unit-v1` remains the default qualification space.

The optional Compose overlay mounts a verified cache and operator-owned qualification evidence read-only. API and worker containers share a private Unix socket with the model. The parser stays separate. There is no hosted adapter, runtime downloader or cross-profile fallback.

## Persistence, activation and retrieval

`cp03c_001` adds `knowledge_embeddings`, the seventeenth entity. Each unit links to a canonical chunk by organization, version and chunk UUID. The same canonical chunk can support independently versioned embedding spaces. The migration preserves every existing 16-dimensional vector and ingest receipt.

Re-index requests are administrator-only and idempotent by tenant, version and target profile. They reuse `durable_jobs`, the existing scheduler, renewable leases and generation fencing. A worker binds the immutable source manifest, completes only while eligible, and atomically verifies contiguous coverage of every source chunk before publishing an index receipt. Attempts use the existing bounded retry and deadline rules. The initial limits are 128 source chunks and 512 embedding units per job. Larger sources remain visible as an explicit indexing failure.

Each organization starts with the offline profile. A semantic activation needs local model availability, operator-owned held-out qualification evidence and a complete current corpus profile. The database rechecks that corpus under the publication fence. With a semantic profile active, new versions can stage but publication requires their semantic index. An administrator can explicitly return to offline. A local provider failure surfaces an unavailable result.

| Staff operation under `/api/v1/orgs/{org}/knowledge` | Access |
| --- | --- |
| `POST /retrievals` | Administrator or support member with current support access |
| `POST /citations/resolve` | Same published-evidence capability, revalidated per request |
| `GET /profile` | Published-evidence staff |
| `POST /profile` | Administrator |
| `POST /versions/{version_id}/reindex` | Administrator, with scoped job status on `GET /api/v1/orgs/{org}/jobs/{id}` |

The API rechecks authority and profile after inference. Query size is bounded by the existing JSON request cap and the model tokenizer. Rate and concurrency caps bound local inference. PostgreSQL filters tenant, active document, staged current publication, exact locale, exact policy scope, active profile and valid index before exact cosine ranking and a stable UUID tie-break. Effective intervals are `[from, until)` at a server-derived instant. No historical time travel or language fallback is exposed. Optional tickets must belong to the same accessible support tenant. No approximate vector index was added. [pgvector cosine operations](https://github.com/pgvector/pgvector)

The response carries up to eight citations and up to 2,500 tokens, using real model token counts for semantic units and labeled estimates in offline mode. It preserves whole excerpts and discounts repeated overlapping spans. Explicit administrator-supplied conflict keys identify competing policy documents within the applicable scope and locale. A detected conflict returns competing citations and a review-required status. Free-form contradiction detection is a later problem.

A citation identifies a document, immutable version and evidence unit, with offsets, excerpt checksum, current publication time, page or heading and profile. Resolution rechecks the current authorized publication, effective time, profile and checksum. The transaction can return a source that is current at its serialization point. A later withdrawal invalidates a later resolution request. Retrieval reports evidence or insufficiency and can distinguish empty policy scope, insufficient similarity, budget exhaustion and provider or index failure.

## Evaluation protocol and observed evidence

The fictional corpus covers current policies and retired distractors in two shops. The frozen v1 dataset has 20 calibration queries and 40 held-out queries. Related policy families stay in one partition. The original targets were hit@5 of at least 90%, mean recall@5 of at least 85%, and at least 85% correct abstention. Source resolution must be 100%. Foreign, stale and mixed-profile evidence must remain zero. [Corpus manifest](../../scripts/fixtures/knowledge/retrieval-corpus-v1.json) · [Frozen labels](../../scripts/fixtures/knowledge/retrieval-labels-v1.json)

Calibration considers cosine thresholds in 0.001 steps and chooses the strongest balanced answerable hit and abstention result, with a stricter threshold breaking remaining ties. The threshold is written before the first held-out query runs. Hit@k is the share of answerable queries with a labeled source in the first k. Recall@k is mean per-query relevant-source coverage. Precision@k uses k slots per answerable query. MRR averages inverse rank of the first relevant source. Correct abstention requires no returned evidence on an unanswerable query, and failures do not count as abstentions. Required-evidence coverage checks all labeled sources, including two-source conflicts. The lexical baseline ranks case-folded query-term overlap against the same applicable source units.

The first genuine exact-search run froze threshold **0.802**. It measured 30/32 hit@1, 32/32 hit@3, hit@5 and hit@8, 100% Recall@5, 32/32 all-required coverage, 8/8 correct abstentions, 2/2 marked conflicts, and 48/48 source checks. MRR was 0.9583. The lexical baseline measured 28/32 hit@1, 32/32 hit@5, 3/8 correct abstentions, and MRR 0.9271. No foreign or stale evidence was observed. The result is a small synthetic benchmark.

The active-profile HTTP replay returned the same held-out evidence sets and revalidated all 48 citations. The pickup conflict rule also flagged two tracking cases, `q21` and `q23`, because an applicable pickup document cleared the threshold. In both cases the required tracking evidence remained in the first three results. The frozen threshold and labels stayed unchanged after these observations.

BGE-small’s upstream FP32 ONNX artifact reports 133,093,490 bytes. No local startup, memory or latency claim is made for BGE. E5’s model and tokenizer together occupy 487,351,240 bytes.

## Reproduction

```powershell
pwsh -NoProfile -File scripts/setup.ps1
$env:FLOWDESK_QUALIFICATION_BROWSERS = 'chromium,firefox,webkit'
pwsh -NoProfile -File scripts/check.ps1 -Smoke
apps/api/.venv/Scripts/python.exe scripts/acquire_embedding.py
apps/api/.venv/Scripts/python.exe scripts/semantic_qualification.py
```

Run the two qualification suites sequentially. The semantic runner writes its calibration threshold, per-case outcomes, lifecycle events and metrics under a disposable ignored artifact directory. The regular CI path uses no model weights. Hosted CP03 CI remains NOT RUN.

The full model-free Windows and Linux Compose run exited 0 in journal `smoke-04d128aebb76.jsonl`. It passed 67 backend tests, ten OpenAPI regressions and five frontend tests. Ruff, ESLint, TypeScript, the production build and the file-based OpenAPI equality check passed. All 38 existing operation IDs remain alongside five additions.

The live smoke run passed the inherited CP01 worker, pgvector and outage checks, the CP02 identity, support and three-browser suites, J01–J15 and B01–B18. A populated CP03-B Markdown fixture completed and retained its source, chunks and receipt across two CP03-C upgrades. Exact retrieval recorded an actual `Limit → Sort → Function Scan` plan and denied a foreign exact vector. Citation resolution returned 403 after a witnessed organization advisory-lock wait and support-access revocation. Test resources were cleaned up by project ownership.

An initial run compared the whole identity projection across revisions and stopped when it encountered the new retrieval-profile field. The revised test compares all historical identity fields and separately asserts the new field’s offline default. The final run passed both assertions.

The final genuine suite exited 0 in ignored evidence directory `cp03c-semantic-5d4f66a3ea58`. The held-out threshold stayed at 0.802. The 40-query HTTP replay matched the frozen exact-search outputs, with 48 successful authorized resolutions. PostgreSQL rejected a wrong profile, wrong dimension and zero-norm query. One interrupted re-index recovered in generation two, and a separate worker exit of 137 after commit produced genuine Redis redelivery and preserved the original receipt. The incomplete activation and unindexed publication returned 409. Complete activation returned 204. During a stopped provider, semantic retrieval returned 503 and ordinary session and ticket-list responses returned 200. Retrieval recovered after restart. Withdrawal returned 404 for the formerly valid citation.

| Genuine measurement | Observed result |
| --- | --- |
| Initial stack startup and model-process restart | 12.98 seconds to stack health, 6.36 seconds to restored model availability |
| Warm query inference with local socket overhead | p50 8 ms, p95 9 ms, 40 queries |
| Exact database probe including container command overhead | p50 234 ms, p95 250 ms, 40 queries |
| End-to-end staff retrieval | p50 47 ms, p95 78 ms, 40 requests |
| Citation resolution | p50 16 ms, p95 32 ms, 48 requests |
| Passage and indexing observations | 7 ms for a short passage, 866 ms for eight tokenizer-safe pieces from 2,339 code points, 36.42 seconds for the indexed current corpus |
| Peak model resource use | 1,183,680 KiB RSS and 1,194,942,464 cgroup bytes observed locally |

The idle Docker Linux engine was restarted after the model-free run to recover host memory before the final semantic rerun. No containers were running at the restart. The previously paused CP02 demo and both of its volumes were preserved.
