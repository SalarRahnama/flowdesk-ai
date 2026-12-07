# CP03-D · Knowledge management and policy retrieval

## Baseline and scope

The qualified parent is `e98ef955256254dee0d429272e3c6667ec4e8793` with tree `ffe8dcaf56a930b723ca12fc0879ef8cd084934b` and migration `cp03c_001`. Its first-parent ancestry is CP03-B `be34cd2080b45c77f4ac5daa2762c4942aa6a7d8`, CP03-A `a30ca4f31cdfce9babe29ab8ae02c23e7a1224e0`, and integrated main `2348c6018919c61c0ae570e3de01360c00442dd2`. This checkpoint retains both embedding profiles, the artifact manifest, frozen labels, and the original evaluation results. [CP03-C evidence](CP03-C.md)

## Staff routes and authority

| Route under `/staff/{org}/knowledge` | Capability |
| --- | --- |
| `/` | Administrator document library with current and latest version information and signed cursor navigation. The API offers no corpus text filter. |
| `/documents/{document_id}` | Administrator document state, immutable version history, replacement upload, and withdrawal. |
| `/documents/{document_id}/versions/{version_id}` | Administrator processing, publication, safe parsed-text preview, and ingestion and indexing monitors. |
| `/profile` | Administrator profile activation or explicit return to the deterministic profile. |
| `/retrieval` | Administrator or support member with current support access. Search and revalidate published policy evidence. |

The existing staff shell verifies organizations before rendering. The knowledge client reuses the fixed-upstream same-origin API, existing cookie and CSRF contracts, and generated OpenAPI types. Direct API authorization remains in force. The workspace holds private data in memory and keys it by session generation, organization, and route. Organization switching or logout unmounts the private scope, cancels reads, and excludes late callbacks. Cross-tab session notices trigger the established full session recheck. Same-origin knowledge changes invalidate excerpt presentation for the affected organization. Fresh server citation resolution remains necessary because server or other-browser changes need no local event.

## Inherited projection and timeout corrections

The qualified list and detail projections omitted current/latest version markers and persisted job links. An administrator could reliably find a job only from a prior acceptance reply. Forward migration `cp03d_001` wraps the existing authorized, RLS-bound inventory and adds bounded metadata to document and version responses. The detailed version view also uses the existing receipt and source-manifest check for semantic compatibility. No relations, role grants to underlying data, or prior migrations changed. Citation responses expose the existing explicit conflict group when present. The 43 operation IDs are unchanged.

The same-origin proxy previously allowed a shorter time for retrieval than the local service's seven-second inference bound. The fixed retrieval route now has an 11-second upstream limit and 13-second client limit. The bounded upload has a 26-second browser deadline to cover proxy body intake and upstream handling. Other staff deadlines and endpoint allowlists are unchanged.

## Business behavior

The upload sends the selected bytes directly, with exact media type, base64url UTF-8 JSON metadata, CSRF, and a browser-generated UUIDv4. A 202 with matching job Location confirms durable acceptance. The persisted job determines when a version becomes staged or fails. Uncertain replies retain the original file, metadata bytes, and key for explicit replay within the open form. Closing, reloading, leaving the organization or expiring the session ends browser recovery. Switching inputs following uncertainty requires an explicit new-upload decision. The browser does not persist sources, retry keys, or queries in browser storage.

Job status is read only for the open version. Active jobs poll every 1.5 seconds under normal conditions, with backoff and Retry-After handling for failures. Terminal jobs stop polling. A hidden tab suspends monitoring. Transient errors retain the last confirmed state and identify it as such. Processed text is rendered inert. Offsets refer to normalized text. The application has no source-blob download or job retry control.

An immutable replacement preserves the previous publication until the backend confirms a new one. Semantic indexing is a separate durable operation. The server verifies staged output, current effective dates, and active profile compatibility on publication. Withdrawal removes current retrieval eligibility while retaining version history. Unknown mutation outcomes trigger state refresh and require review before another request.

## Retrieval and evidence

The form submits deliberate staff query text with explicit scope, locale, and result count. It enforces 1,000 Unicode code points and 4 KiB of actual UTF-8 JSON. The returned profile, evidence count, token usage, applicability and cosine similarity are shown beside the source excerpts. Cosine similarity is a ranking metric. The warning for competing policy groups asks staff to review the sources. The two historic tracking false flags remain documented in CP03-C.

Opening a citation fetches current server evidence. Resolution displays the returned span, offsets, version, checksum, and the time of the successful check. If a citation is stale or unavailable, the old excerpt is concealed. A model provider outage is explicit. Deterministic qualification must be chosen by an administrator. This workspace has no response generation and leaves the optional ticket shortcut for later evaluation.

## Reproduction

Run the heavyweight suites sequentially from the repository root with the Docker Linux engine available. Allow at least 4,096 MiB of available host RAM before launching the genuine browser suite. The standalone semantic suite retains its 2,400 MiB launch threshold, and the runtime stop floor remains 1,500 MiB. The embedding container is capped at 1,800 MiB.

```powershell
pwsh -NoLogo -NoProfile -File scripts/setup.ps1
$env:FLOWDESK_QUALIFICATION_BROWSERS = 'chromium,firefox,webkit'
pwsh -NoLogo -NoProfile -File scripts/check.ps1 -Smoke
$env:FLOWDESK_NODE = (Resolve-Path .toolchain/node-v24.23.0-win-x64/node.exe).Path
apps/api/.venv/Scripts/python.exe scripts/semantic_qualification.py --browser --preflight-only
apps/api/.venv/Scripts/python.exe scripts/semantic_qualification.py --browser
```

The separate browser-only runner is `scripts/knowledge_workspace_integration.py`. The model-free browser suite runs inside the existing integration job. Hosted CP03 CI was not run and requires separate publication authorization. Synthetic review captures and JSON evidence are retained under ignored `.artifacts` paths.

## Earlier qualification attempts

- Frozen Windows setup and `scripts/check.ps1` exited 0 with 67 backend tests, 10 OpenAPI tests, five frontend tests, current-schema equality, Ruff, ESLint, TypeScript, and the Next.js production build. Workflow, PowerShell and Bash syntax checks passed.
- The clean Linux build completed. The first full run stopped on the inherited exact database-function catalog assertion. The updated assertion preserves the previous checks and verifies the new function's owner, security-definer configuration, runtime access and worker/scheduler/public denial. The following run passed that check, all 15 J experiments, all 18 B families plus their named variants, the inherited offline retrieval checks, and populated CP03-C rollback and re-upgrade without changing document rows.
- In that rerun, D19 passed with real late upload and publication callbacks. The final stale-citation browser assertion counted the identical search-input value along with excerpts. The assertion now targets rendered excerpt nodes. The corrected dedicated browser runner exited 0 in journal `cp03d-browser-c8f8853dc5e6.jsonl`. It verified the full model-free journey, revalidated the source with 200 before withdrawal and rejected it with 404 after withdrawal. Independent PostgreSQL reconstruction confirmed three version records, three source references, two successful one-chunk jobs, one malformed PDF receipt, no foreign rows, and a single logical acceptance for the replayed key. Additional Chromium, Firefox, and WebKit checks passed.
- The ten unique model-free screenshots were visually inspected in `cp03d-browser-c8f8853dc5e6-knowledge`. Desktop captures are 1440 × 1000 and the two mobile captures are 390 × 1000. Browser layout checks covered 360, 390, 768, 1024, 1440, and 1920 pixels.
- Three genuine E5 attempts booted the pinned service. They stopped before the first inference at 1,194 MiB, 1,243 MiB, and 1,192 MiB free host RAM, below the 1,500 MiB stop floor. All three isolated projects were cleaned up. These starts produced no genuine browser or held-out evaluation results.

## CP03-D-Q recovery and genuine qualification

The configured origin resolved to the expected main commit. GitHub identified the repository as `SalarRahnama/flowdesk-ai` with repository ID `1483144468`. The configured origin was preserved.

The Windows host had 15,613 MiB physical memory. Docker reported a 7.38 GiB Linux guest and the checkout drive had approximately 140 GiB free. The first resource check measured 3,442 MiB available and no active qualification containers. After availability recovered, the genuine browser suite launched with 4,837 MiB available. Post-startup availability was 3,885 MiB and the minimum sampled through teardown was 3,480 MiB. The harness raises the browser launch guard to 4,096 MiB, checks again after image preparation, and samples availability every 500 ms through owned cleanup. The candidate ran one E5 service with the browser and held-out phases executed sequentially. The hosted provider path was unused. The browser runner captures completed ingestion and semantic indexing with persisted compatibility visible. No owner applications were stopped. For future runs, aim for 4–5 GiB available with other qualification projects stopped and builds finished before inference.

The genuine command exited zero in local journal `cp03d-semantic-57bd655e673f`. Both previously approved cached E5 files matched the pinned SHA-256 values. The configured ONNX FP32 service retained its 384 dimensions, 512-token input limit, two inference threads, four-sequence batch cap, and network isolation. Peak service RSS was 1,183,692 KiB and cgroup peak was 1,200,287,744 bytes.

| Browser gate | Observed outcome |
| --- | --- |
| D12–D13 | Activation rejected an incomplete index and succeeded after durable indexing. The browser displayed receipt-backed compatibility. |
| D14–D16 | A paraphrased tracking query returned genuine E5 evidence. An unanswerable query showed insufficient relevance. Competing policy sources carried a potential-conflict warning. |
| D17 | The original citation resolved with HTTP 200 before supersession. Afterward it returned 404 and the browser removed the outdated excerpt. |
| D20 | Stopping the provider returned explicit semantic unavailability while support remained reachable. Genuine retrieval recovered after restart. |

Independent PostgreSQL reconstruction for synthetic document `b2add149-6185-4dea-839a-fa0ba2dcf192` found one logical acceptance for each immutable version and its associated ingest and semantic-index jobs. Each version had one parsed chunk and one compatible semantic unit. All four jobs completed in one attempt with durable receipts. Both versions recorded publication, and the document ended withdrawn with no current version. The original citation stayed invalid, withdrawn evidence was excluded from new retrieval, and no foreign-tenant rows were recorded for the journey. The initial version was published under the offline profile after its semantic indexing so that activation could validate the current published corpus. The replacement was published under the active semantic profile.

The immutable CP03-C labels and corpus were replayed at threshold 0.802. Calibration remained historical. The 40 held-out queries included 32 answerable and eight unanswerable cases.

| Measure | Candidate result |
| --- | --- |
| Hit@1 / @3 / @5 / @8 | 30/32, 32/32, 32/32, 32/32 |
| Recall@1 / @3 / @5 / @8 | 90.625%, 100%, 100%, 100% |
| Precision@1 / @3 / @5 / @8 | 93.75%, 35.42%, 21.25%, 13.28% |
| MRR and required-evidence coverage | 0.9583 and 32/32 |
| Abstention, false-positive evidence, and citation resolution | 8/8, 0/8, and 48/48 |
| Conflicts | Two expected flags and the two known additional tracking warnings on q21 and q23 |
| Unauthorized, stale, mixed-profile evidence, failed or skipped requests | Zero |
| Model, HTTP retrieval and citation p50/p95 | 8/10 ms, 47/63 ms, and 16/32 ms |

The suite also verified provider failure and recovery, rejection of wrong profile and vector shape, interrupted claim recovery, and redelivery after receipt persistence. The genuine journal contains the per-query results, resource samples, and PostgreSQL evidence. Nine new synthetic screenshots were visually inspected, including the active profile, completed index, evidence, citation, abstention, conflict and stale citation. The review archive retains the ten earlier model-free screenshots with their original attribution. Dataset labels SHA-256 is `169cb7290a6a7664e14d8fb7aefcfad5216a1b1bb085941977f7d8aaf0eb21cd` and corpus SHA-256 is `6fc634e045468581113bc10e5034ee4360cbb52643a521944444f4ff8a50c3b1`.

## Final integrated model-free smoke

The frozen Windows setup and complete `scripts/check.ps1 -Smoke` command each exited zero, with Chromium, Firefox, and WebKit selected. The smoke journal is `smoke-9be5fd5f7936.jsonl`. The command passed Ruff lint and format, 67 backend tests, ten OpenAPI portability tests, five frontend tests, current FastAPI contract equality, ESLint, TypeScript, and the Next.js production build. Workflow YAML and the applicable PowerShell, Bash, and browser runner syntax also passed local checks.

The clean Linux Compose build took 358 seconds. The integrated run passed the seven CP01 worker experiments, plus successful Redis reconnect. PostgreSQL and Redis outage probes independently observed direct and same-origin readiness change from 200 to 503 and return to 200. The inherited live identity, support database, and business HTTP suites ran 14, 13, and 16 tests. The CP02 browser journey and compatibility checks passed, followed by J01–J15, B01–B18 and their named variants, deterministic retrieval, and the model-free knowledge journey. The final knowledge browser checks passed on Chromium, Firefox, and WebKit, including delayed tenant responses, cross-tab session change, unknown upload acceptance, and stale citation suppression.

The database catalog confirmed 17 entities and forced RLS on all five knowledge tables. The scoped privilege checks verified the new function's owner, search path, allowed runtime caller, and denied worker, scheduler and public execution. Populated rollback and re-upgrade preserved document rows. Both protected downgrade checks rejected destructive transitions with populated records, and disposable resource cleanup passed. OpenAPI retained 43 distinct operation IDs.
- Official Mermaid parsing and hosted CP03 CI were not run.

## Isolated synthetic demo

The Windows PowerShell demo helper stores the synthetic password using Windows DPAPI for the current OS user. `-Knowledge` uses its own project name, state file and volumes. It prints the actual loopback routes. Use `admin-a@flowdesk.test` for management and `agent-a@flowdesk.test` for retrieval. Retrieve the password in a private local terminal. The optional semantic overlay uses the two previously approved cached E5 files and a local qualification directory containing `semantic.json`.

```powershell
pwsh -NoLogo -NoProfile -File scripts/demo.ps1 -Knowledge -Action Start
pwsh -NoLogo -NoProfile -File scripts/demo.ps1 -Knowledge -Action ShowPassword
pwsh -NoLogo -NoProfile -File scripts/demo.ps1 -Knowledge -Action Status
pwsh -NoLogo -NoProfile -File scripts/demo.ps1 -Knowledge -Action Stop
pwsh -NoLogo -NoProfile -File scripts/demo.ps1 -Knowledge -Action Start -Semantic -SemanticEvidence <local-qualification-directory>
```

Stop retains volumes. If the optional semantic profile is enabled, subsequent starts reuse the recorded overlay. Administrators can explicitly return to deterministic mode in the browser. The previous CP02 demo uses a different project and state file.

The model-free start command exited zero in an isolated demo project after both qualification stacks had stopped. It provisioned synthetic staff and three current policy documents. Live checks verified loopback-only exposure, readiness HTTP 200, Chromium sign-in for an administrator and support agent, document access for management, HTTP 403 for agent management access, and one retrieved policy excerpt under the deterministic profile. Shutdown exited zero and preserved all four demo volumes. The optional semantic demo was not started. The genuine isolated qualification exercised the pinned service independently.

## Checkpoint disposition

CP03-D passed the mandatory local model-free and genuine E5 qualification. The sanitized review archive is `.artifacts/cp03d-review.zip`. Its manifest binds the verification commands and outcome to the qualified local commit and tree. The archive retains synthetic captures, frozen per-query evidence, PostgreSQL findings, and separately labeled historical CP03-C metrics. Hosted CP03 CI and official Mermaid parsing were not run. CP03-E remains unstarted.
