# CP03-E · Integrated knowledge qualification

## Baseline and scope

The candidate builds on CP03-D `12f15689a8f5022c3b514028028a68524b12cb73` and its tree `c010147a3f467804731264eb0aacd3ec9970676d`. The branch retains all four CP03 implementation commits above integrated main `2348c6018919c61c0ae570e3de01360c00442dd2`. GitHub repository `1483144468` retains owner account `121822204`. The renamed repository is [SalarRahnama/flowdesk-ai](https://github.com/SalarRahnama/flowdesk-ai). The configured origin now uses the canonical URL. Historical commits retain the previously verified public noreply identity.

CP03 implements private source ingestion, durable indexing, and organization-scoped policy evidence retrieval. The catalog has 17 implemented entities, Alembic head `cp03d_001`, and 43 OpenAPI operation IDs. CP04 owns reasoning and workflow consumption.

## Source-review coverage

| Area | Source and verification paths |
| --- | --- |
| PostgreSQL catalog, roles and migration | `bootstrap.py`, `migrate.py`, `migrations/versions/cp03a_001` through `cp03d_001`, and `scripts/knowledge_privileges.py`. Check role memberships, grants and default grants, composite key rejection, forced RLS, function owners and search paths, and populated migration recovery. |
| Upload, file limits and storage | `knowledge_api.py`, `knowledge_limits.py`, `knowledge_source.py`, `knowledge_operator.py`, the Next.js v1 route, and the B-family probes. Verify canonical request hash, exact byte limits, late revocation and concurrent acceptance, private finalization, and maintenance fencing. |
| Parser boundary | `knowledge_parser.py`, `knowledge_parse.py`, `infra/docker/compose.yaml`, and parser and B-family probes. Verify network isolation, scoped socket and temporary files, peer UID, child resource limits, bounded normalized output, and inert Markdown display. |
| Durable processing | `worker.py`, `knowledge_worker.py`, the CP03 job functions, and the J-, B- and C-family probes. PostgreSQL owns accepted work and receipts. Redis is an opaque wake-up signal. Lease fences apply after row and organization locks. |
| Model, operator evidence, indexing | `embedding.py`, `embedding_service.py`, `scripts/acquire_embedding.py`, the CP03-C functions, `infra/docker/semantic.yaml`, and the genuine qualification harness. Check the pinned artifact and runtime, projection and isolation, source manifest and receipt, completeness, and profile authorization. |
| Retrieval and citations | `retrieval_api.py`, CP03-C rank and resolve functions, `scripts/retrieval_integration.py`, and the frozen and supplementary evaluators. Verify guards before rank limits, current actor and profile after inference, deterministic ties, whole evidence budgets, and citation revalidation. |
| Workspace and verification | Staff and knowledge components, the typed client and generated contract, browser runner, integrated smoke entry point, demo tooling, and `.github/workflows/cp01.yml`. Verify same-origin behavior, scope changes, bounded polling, ambiguous actions, keyboard and reflow, and model-free default CI. |

## Findings and disposition

| Finding | Severity | Evidence and correction | Regression |
| --- | --- | --- | --- |
| E01 · Incidental conflict promotion | Medium | `retrieval_api.py:192` selected and promoted a shared group whenever any member passed the threshold. On q21 and q23 tracking ranked first and pickup passages drove the warning. The leading relevant group now requires two independently relevant documents and both must appear within the response budget. | Versioned selector fixture, live applicability and limit assertions, preserved q21/q23 known-case replay. |
| E02 · Response-order evidence gap | Medium | In `scripts/semantic_qualification.py:500` the historical HTTP harness compared source sets. Ordered HTTP evidence and citation-resolution counts are now retained per query and reconstructed independently. Deduplication is by source label for ranking. Repeated evidence IDs fail validation. | Frozen HTTP replay and supplementary challenge results. |

The potential-conflict indicator uses administrator group metadata and scoped relevance. A group can contain compatible policies, and a conflict lower in the result set can go unflagged. Staff must review the sources and their applicability. Precision against actual incompatible rules is distinct from conformance to the conservative warning contract.

The retrieval and resolver functions serialize their authority and publication-sensitive database reads with the existing organization fence. A response valid at that boundary can arrive at the browser after a later withdrawal or permission change. Citation resolution checks current authority and eligibility again. Consumers must revalidate before relying on an earlier source.

The original corpus and label blobs remain byte-for-byte unchanged in Git. The 20 calibration and 40 held-out queries have disjoint labeled families. The 24 supplementary texts are distinct from the original query texts and reuse some policy families. Their source labels refer to fictional document-level evidence, while each returned span is checked through the resolver. The synthetic corpus and shared policy families limit claims about generalization.

The 20 selector cases model already-filtered ranker inputs. For semantic contradiction labels they include five incompatible leading groups and one deliberately misgrouped but consistent policy pair. Live filtering checks exercise the actual PostgreSQL applicability rules. The challenge set includes multilingual questions, multi-source requests, near misses, an instruction-like unpublished distractor, and tenant-specific tracking.

## Frozen and supplementary evaluation

| Metric | Historical CP03-C policy | CP03-E ordered HTTP replay |
| --- | ---: | ---: |
| Hit@1 / @3 / @5 / @8 | 30/32, 32/32, 32/32, 32/32 | 32/32, 32/32, 32/32, 32/32 |
| Mean Recall@1 / @3 / @5 / @8 | 90.63%, 100%, 100%, 100% | 96.88%, 100%, 100%, 100% |
| MRR | 0.9583 | 1.0000 |
| Required source coverage | 32/32 | 32/32 |
| Abstention and citation resolution | 8/8 and 48/48 | 8/8 and 48/48 |
| Conflict TP / FP / TN / FN | 2 / 2 / 36 / 0 | 2 / 0 / 38 / 0 |

Fixed-slot precision at 1, 3, 5 and 8 was 100%, 35.42%, 21.25%, and 13.28% on CP03-E. Precision over returned distinct sources at those cutoffs was 100%, 75.56%, 70.83%, and 70.83%. The historical ordering calculation still runs as a comparison and reproduces the original counts. The observed HTTP improvement comes from no longer promoting incidental groups on q21 and q23. Those two cases are known regressions, and the 40-query replay uses the original frozen set.

The supplementary challenge returned at least one labeled source for all 21 answerable queries and all required sources at five. It correctly abstained on two of three unanswerable queries. Case x21 retrieved two irrelevant but authorized excerpts for an instruction-like request. The staged instruction source was excluded and the operation remained a read. All 46 returned citations revalidated. The single expected challenge conflict was flagged and there were no extra warnings. Both sets had zero failed requests and zero unauthorized, stale or incompatible citations in exercised paths. No threshold tuning followed the challenge.

All 20 selector cases matched their warning contract. Against their incompatible-rule labels, the outcomes were five true positives, one false positive, fourteen true negatives, and zero false negatives. Precision was 83.33% and recall was 100%. The false positive was the intentionally grouped consistent pair. This demonstrates the metadata boundary on a constructed fixture. It does not estimate warning precision in production.

## Genuine local replay before the extended race checks

The genuine browser command exited zero. The pinned profile is `e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3`. Both approved artifact hashes matched before startup. The runtime used ONNX Runtime 1.26.0, Tokenizers 0.22.2, and NumPy 2.4.4. The service retained CPU-only FP32, 384 dimensions, a 512-token input limit, two inference threads, four sequences per tensor batch, and a disconnected network namespace.

The genuine journey verified incomplete activation rejection, durable indexing and activation, retrieval and abstention, conservative conflict display, supersession, stale citation revocation, withdrawal, and provider recovery. PostgreSQL independently reconstructed the two published versions and all four terminal receipts. Each version had one current-generation ingestion effect, one normalized chunk and one compatible semantic unit. The original upload replay preserved its accepted identifiers. At the end both versions were withdrawn and no foreign rows were recorded for the document.

Cached Compose startup took 13.4 seconds. Available host memory was 6,630 MiB before build, 4,571 MiB after startup, and at least 3,801 MiB throughout qualification. Peak model RSS was 1,184,252 KiB and cgroup peak was 1,180,049,408 bytes. Query inference was 8/9 ms p50/p95 across 40 cases. Live retrieval was 47/62 ms across 40 requests, and citation resolution was 16/32 ms across 48. Corpus indexing took 35.5 seconds.

The frozen labels SHA-256 is `169cb7290a6a7664e14d8fb7aefcfad5216a1b1bb085941977f7d8aaf0eb21cd`. The corpus SHA-256 is `6fc634e045468581113bc10e5034ee4360cbb52643a521944444f4ff8a50c3b1`. The separate challenge SHA-256 is `354ee6a0b92ad1c7674db59b35a7bd235ab36f1b1c813185ef5b73da0b3bee8f`. These values were measured on the local files used by the run.

## Final genuine run and indexing races

The final genuine command exited zero and repeated the same frozen and supplementary results. A withdrawal and a tenant suspension each occurred while a semantic indexing worker held its lease. The respective terminal reasons were `document_withdrawn` and `tenant_ineligible`. PostgreSQL counted zero semantic units for either job. When offline publication raced semantic activation, publication returned 204 and incomplete activation returned 409. Two concurrent activation requests succeeded once the index was complete. Publication and withdrawal preserved the terminal indexing receipt.

The final run launched with 5,315 MiB available, started its stack in 13.0 seconds, and reported 4,096 MiB available after startup. The lowest sampled availability was 3,277 MiB. Peak model RSS was 1,184,256 KiB and cgroup peak was 1,179,959,296 bytes. Inference p50/p95 was 8/9 ms for 40 queries, retrieval 47/78 ms for 40 requests, and citation resolution 16/32 ms for 48. Indexing took 36.8 seconds. The provider and browser recovered from the isolated provider stop, and owned cleanup passed.

## Live security boundaries

The PostgreSQL probe observed 17 entities, five forced knowledge RLS tables, four cross-tenant composite foreign-key denials, nine direct runtime denials and twenty scheduler and worker denials. Worker claims resolved the tenant from the durable job and restored transaction context after rollback and cancellation. The design trusts separately scoped local operator and runtime credentials. A privileged database or host compromise remains outside the application isolation boundary.

The source path uses exact byte counting and timeouts at both HTTP boundaries, a separate 4 KiB intake limit, immutable server-generated blob names, checksum read-back, idempotent database acceptance and an operator maintenance fence. A canceled or failed transaction can leave an orphan pending operator inspection. The parser probe observed network denial, absence of credentials and source mounts, child CPU/memory/output restrictions, and supervised termination. The PDF checks cover known active features and representative malformed or unsupported inputs. Comprehensive malware classification is outside this scope.

## Integrated model-free run

The frozen setup and full Windows `scripts/check.ps1 -Smoke` command exited zero. The run covered 87 backend tests, ten OpenAPI portability tests, five frontend tests, current generated schema equality, Ruff, ESLint, TypeScript, and a production Next.js build. The model-free Linux build used no model artifacts and took 349 seconds without build-layer cache. Workflow YAML, PowerShell, Bash, and the browser runner passed syntax checks. The ERD received a structural check. Official Mermaid rendering was not run.

The live suite passed all seven inherited CP01 worker experiments plus Redis reconnect, PostgreSQL and Redis outage recovery, 14 identity tests, 13 support database tests, and 16 support HTTP tests. It passed J01–J15 and the 18 B families with five additional variants. The new HTTP tests verified staged projection denial, foreign record denial, private storage-key exclusion, and conflict applicability over real PostgreSQL. The populated rollback and upgrade probes preserved owned records and readiness recovered.

The full Chromium browser journey passed, with focused compatibility in Chromium, Firefox, and WebKit. It exercised delayed cross-tenant document, chunk, job, profile and retrieval responses, same-organization route changes, late upload and publication callbacks, and cross-tab logout and different-user sign-in. Keyboard checks covered dialog access, visible focus, Escape and focus restoration. The upload button contrast measured 5.38:1. Reflow and role-based job status were exercised. This is targeted accessibility evidence. Owned cleanup passed.

## Evidence and demonstration

Twelve visually reviewed screenshots cover model-free management and genuine retrieval, including the job, active profile, citation detail, abstention, conflict, stale citation and mobile states. The local review bundle contains synthetic screenshots and sanitized per-query observations, tied to the qualified commit and tree. Model weights, raw logs, credentials and browser state stay outside Git.

The recorded model-free demo upgraded successfully. Readiness returned 200, synthetic staff signed in, all three current documents were retained, and the support agent retrieved one policy excerpt with the deterministic profile and received 403 for management. Chromium passed the focused access and keyboard checks. Only the web port bound to loopback. The owned stop succeeded and retained all four volumes. Optional semantic demo provisioning was not run. The separate genuine qualification exercised the pinned model through the real workspace.

GitHub-hosted CI provides a separate model-free result on the draft pull request. The CPU measurements describe the local benchmark host. Production-scale corpus performance, wider relevance and accessibility, and reasoning over revalidated evidence require separate qualification.

## Reproduction

Run the heavyweight suites sequentially. The default stack and hosted workflow use the deterministic profile and require no model files. Genuine qualification uses the previously approved local cache of Multilingual E5-small, revision `614241f622f53c4eeff9890bdc4f31cfecc418b3`, and threshold 0.802. The genuine browser launch gate is 4,096 MiB available host RAM, the standalone gate is 2,400 MiB, the runtime floor is 1,500 MiB, and the container limit is 1,800 MiB.

```powershell
pwsh -NoLogo -NoProfile -File scripts/setup.ps1
$env:FLOWDESK_QUALIFICATION_BROWSERS = 'chromium,firefox,webkit'
pwsh -NoLogo -NoProfile -File scripts/check.ps1 -Smoke
$env:FLOWDESK_NODE = (Resolve-Path .toolchain/node-v24.23.0-win-x64/node.exe).Path
apps/api/.venv/Scripts/python.exe scripts/semantic_qualification.py --browser --preflight-only
apps/api/.venv/Scripts/python.exe scripts/semantic_qualification.py --browser
apps/api/.venv/Scripts/python.exe scripts/retrieval_metrics.py <evidence-directory>/heldout-http.jsonl
```

The [CP03-D demonstration instructions](CP03-D.md#isolated-synthetic-demo) describe local-only staff provisioning, model-free startup, and the optional semantic overlay. Only the web service publishes a loopback port. Stop retains the demo volumes.
