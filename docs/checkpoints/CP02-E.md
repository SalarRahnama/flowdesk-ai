# CP02-E · Support operations qualification

CP02 implements staff identity, organization-scoped support and commerce records, submit-only public intake, and the staff workspace. Public submissions remain unverified. Customer case access, payment operations, external message delivery and AI are outside this checkpoint.

## Reviewed baseline

| Checkpoint | Commit |
| --- | --- |
| Integrated CP01 | 39decbd6d4ddb64163e06cbf424de003f91a585c |
| CP02-A | 3a3b513e4934124227253b3012add9b18d4884c0 |
| CP02-B | 692ce9a588208386a3c03d5d85cf41bfc91ffb44 |
| CP02-C | 45825b6858f6fbbe5bb82641c40e2b69943a346a |
| CP02-D | 81cef5de5d757cb9dbf3cb5ef5b5f82ac58d094b |

Review covered CP02 implementation and checkpoint evidence, the trust boundaries in [architecture](../architecture.md) and [security](../security.md), and the executable paths from browser and HTTP through SQL and Compose. The merged [CP01 PR](https://github.com/stupidtallguy/flowdesk-ai/pull/2) and its [post-merge run](https://github.com/stupidtallguy/flowdesk-ai/actions/runs/47346626854) are historical evidence.

## Findings register

| ID and severity | Source | Invariant and baseline observation | Correction and regression |
| --- | --- | --- | --- |
| E01 High | [CP02-B ticket triggers](../../apps/api/src/flowdesk/migrations/versions/cp02b_001.sql#L114) | Ticket creation requires a revision-1 history event. The existing deferred transition trigger applied on UPDATE, so a permitted direct INSERT could omit creation history. | CP02-E validates existing rows and adds a deferred creation guard. The runtime SQL test omits the event and expects SQLSTATE 23514 at commit, then verifies a paired insert commits. |
| E02 High | [CP02-A activity renewal](../../apps/api/src/flowdesk/migrations/versions/cp02a_001.sql#L140) | An idle-expired session must stay expired. The renewal statement could wait on a lock after computing its eligibility and renewal time. | Renewal checks the database clock after obtaining the session row lock. The integration test holds the row until actual expiry and asserts no timestamp changed. |
| E03 High | [CP02-A membership dispatch](../../apps/api/src/flowdesk/migrations/versions/cp02a_001.sql#L171) | Membership writes must honor session and account changes before committing. The original procedure took the organization lock without holding the acting session or account. | The callable wrapper takes the same authority fence as support writes. The runtime role cannot call its inner procedure. An HTTP test releases a real revocation lock and verifies unchanged membership. |
| E04 Medium | [Support transition service](../../apps/api/src/flowdesk/support_service.py#L70) | A strong ETag covers the complete ticket. Comparing only the revision at dispatch could accept an operator-side edit at the same revision between read and effect. | Compare the expected ticket snapshot under lock. An HTTP race expects 412 and independently confirms one original event and no transition. |
| E05 Medium | [Intake service](../../apps/api/src/flowdesk/support_service.py#L118) | Random slugs must have bounded state and leave the eligible global budget intact. The old test demonstrated exhaustion of the shared eligible budget by 120 unknown slugs. | Unknown or disabled organizations share one expiring counter. Verify the unknown flood leaves a valid replay available and separately test the eligible aggregate and per-shop ceilings. |
| E06 High | [Staff client scope](../../apps/web/src/app/staff/staff-workspace.tsx#L116) | Open tabs must clear private state on same-origin account changes. The original workspace only reacted to its own routes or API results. Browser restoration could show stale private DOM. | Broadcast changes without identity material, conceal private content before suspension, and reload authority before rendering. Tests release a genuine delayed response after logout and different-user sign-in. |
| E07 Medium | [Inbox creation dialog](../../apps/web/src/app/staff/support-inbox.tsx#L20), [reply and note composer](../../apps/web/src/app/staff/support-ticket.tsx#L223) | A late creation callback could take over a different ticket view. An unsuccessful refresh could unlock an ambiguous reply or note. | Scope the creation dialog to its opening route and require a successful refresh before acknowledging review. The Chromium suite forces a failed saved-record refresh and checks resend remains disabled and discards a late creation response after navigation. |
| E08 Medium | [Workspace styles](../../apps/web/src/app/support.css#L36) | A pale outline was the only visible boundary for standard inputs against a white surface. | Increase input and control border contrast. The browser test checks actual computed contrast on the sign-in form and focused controls. |
| E09 High | [CP02-A function grants](../../apps/api/src/flowdesk/migrations/versions/cp02a_001.sql#L264), [CP02-E privileges](../../apps/api/src/flowdesk/migrations/versions/cp02e_001.sql#L34) | Privileged functions must be callable only by intended roles. PostgreSQL catalog inspection observed PUBLIC execution on a staff identity definer after the historical migration attempted to revoke it as schema owner. | Revoke as the actual function owners, restrict future defaults and grant intended execution. Catalog checks cover both namespaces and explicitly deny intake-role access to staff definers. |

## Authorities and trust boundaries

Organization routes require a live account and session, active organization, and current membership. Support routes also require enabled support access. Administrator and support roles can independently exercise their support capabilities. Assignment requires administrator authority and an active assignee in the same organization. Staff POST and PATCH operations require exact Origin and a session-bound CSRF proof, except login, which requires a separate short-lived pre-login proof. Read-only Team uses the underlying membership read capability.

| Staff operation below /api/v1 | Required authority |
| --- | --- |
| GET /auth/csrf, POST /auth/login | Pre-login bootstrap and origin-bound login proof |
| GET /auth/session, GET /organizations | Live session, active memberships only in the organization list |
| POST /auth/activity, POST /auth/logout | Staff session proof and exact Origin |
| GET /orgs/{org} | Active membership |
| GET /orgs/{org}/memberships and detail | members:read |
| POST /orgs/{org}/memberships and PATCH membership detail | Administrator effect fence |
| Ticket queue and detail GET | tickets:read |
| Ticket POST and ticket PATCH | tickets:create and tickets:update respectively |
| Ticket assignment POST | tickets:assign and a current ETag |
| Ticket messages and notes GET/POST | Each resource's own read or write capability |
| Ticket events GET | events:read |
| Customer and order list/detail GET | customers:read and orders:read respectively |

Session cookies use opaque 256-bit identifiers, a digest-only database representation, bounded idle and absolute expiry, and server-side revocation. Password verification uses Argon2id and requires the same credential verifier under lock immediately before issuance. A mutation serialized before revocation may commit. A mutation that waits behind revocation must resolve authority again. Membership mutation and staff support mutation use account, session, and organization order before resource locks.

The database has four identity and eight support entities. Membership and all support tables require FORCE RLS. The application uses transaction-local tenant context and an unprivileged runtime role. The support schema adds eleven composite foreign keys. Data owners and narrow definer roles remain separate from application login. RLS constrains correctly attached runtime transactions. A broadly compromised application process can choose its own database context, so endpoint authority checks and database isolation are both essential.

The intake role can write only the narrowly scoped public ticket, inbound message and event. Its limited replay read uses digests. The submit-only endpoint omits staff cookies and returns generic acceptance. An enabled-organization lookup classifies the rate-limit bucket, while PostgreSQL independently rechecks eligibility at the write boundary. A duplicate key and matching canonical payload recover one logical intake effect. Genuine customer identity and seeded synthetic proof are deferred to an authorized verification checkpoint. A staff association or candidate match does not establish order ownership.

The browser keeps private state in memory and scopes reads to staff session, organization, view and query. Session change broadcasts contain a fixed signal. Private shell and JSON responses request no storage. Content remains text, with controls for framing, referrers, base URI, MIME sniffing and form targets. A full script/asset CSP and production ingress validation remain deployment work. Non-idempotent staff writes require review after ambiguous transport results. Public replay key and payload survive only in the mounted form.

## Qualification and reproduction

Use the repository-pinned environment and named isolated project created by the smoke harness. Browser binaries must come from the pinned Playwright release.

~~~powershell
pwsh -NoProfile -File scripts/setup.ps1
$env:PATH = (Resolve-Path .toolchain/node-v24.23.0-win-x64).Path + ';' + $env:PATH
.toolchain/pnpm.exe --dir apps/web exec playwright-core install firefox webkit
$env:FLOWDESK_QUALIFICATION_BROWSERS = 'chromium,firefox,webkit'
pwsh -NoProfile -File scripts/check.ps1 -Smoke
~~~

The smoke harness retains CP01 worker and dependency-outage probes, all identity, support database and HTTP suites, the complete Chromium workspace suite and additional focused engine qualification. The PostgreSQL verifier reconstructs one browser-created ticket and its actual event, message and note rows. The CP02-E migration has a disposable rollback to CP02-C for row-preservation tests. The demo uses a forward upgrade only.

Use the existing synthetic demo without re-seeding its volumes.

~~~powershell
pwsh -NoProfile -File scripts/demo.ps1 -Action Upgrade
pwsh -NoProfile -File scripts/demo.ps1 -Action Status
pwsh -NoProfile -File scripts/demo.ps1 -Action ShowPassword
pwsh -NoProfile -File scripts/demo.ps1 -Action Stop
~~~

Retrieve the synthetic password on the owner machine. Keep it out of screenshots and shared evidence. Demo URLs use loopback and the port shown by Status.

## Local verification evidence

The Windows verifier completed with 16 backend pytest cases, 10 OpenAPI portability cases, five money and request-size cases, 14 identity integration cases, 13 support database cases, 16 support HTTP cases and all 10 workspace browser groups. Ruff, ESLint, TypeScript, the production build and live OpenAPI equality passed. Actionlint, PowerShell and Bash syntax checks, internal Markdown links and Git consistency passed. Both dependency audits reported zero advisories. A fresh Git archive passed new frozen installations, OpenAPI equality, backend tests and production build using the existing pinned interpreter and package caches.

The isolated no-cache Linux Compose run verified PostgreSQL 17.12 with pgvector 0.8.7, a real vector distance of 4 and Redis 8.6.8. All seven CP01 worker experiments and the Redis reconnect receipt passed. The PostgreSQL and Redis outages preserved 200 liveness, produced 503 readiness and recovered to 200. Exact CP01 bootstrap, a fresh full migration chain, populated CP02-A and CP02-B upgrades, populated CP02-C rollback and re-upgrade, incompatible-head readiness, and populated downgrade rejection passed. CP02-C to CP02-E preserved every row across 12 entities with both repetitions and the same database container.

Chromium 158.0.8127.108 ran the full browser suite across 360, 390, 768, 1024, 1440 and 1920 CSS pixels. Playwright 1.65.2 drove the focused journey with Chromium, Firefox 159.0 and WebKit 27.2 at 1440, 720 and 360 CSS pixels. Chromium and Firefox used keyboard inputs for the full focused journey. WebKit used a pointer to open the result link and keyboard inputs for the forms and actions. Actual checks covered focus, labels, live status, target size, reflow, reduced motion and rendered contrast. The input border measured 3.77:1 and enabled text samples measured 5.38:1 through 7.66:1. Chromium reloaded the protected view after navigating back with changed cookies. Its persisted-page handler was exercised separately with a controlled lifecycle event.

PostgreSQL reconstructed the final synthetic browser ticket with Shop A scope, pending status, revision 3, the expected assignee, two messages, one note, three history events, one intake effect and no foreign effect. The local reply was stored without delivery. Sampled through the loopback proxy on two populated synthetic tenants, five staff reads had medians of 7–9 ms and p95 of 8–11 ms (12 samples per read, three warm-ups). The inbox navigation median and p95 were 126 and 133 ms (eight samples, two warm-ups). Same-key intake replay measured 9 and 10 ms (six samples, two warm-ups). These samples characterize the local fixture only.

The first normal smoke run exposed the inherited PUBLIC function grant. Iterative browser runs corrected the harness's shared-context setup, accessible-label lookup, denial expectation and key direction. The first run with stricter default privileges exposed a permission error when recreating the historical CP02-A schema after rollback. The disposable down migration now restores the original defaults before historical functions are recreated. Forward CP02-E reapplies restrictive defaults and narrow grants.

## Review and release boundaries

Local qualification, independent source review, hosted CI, integration into main, and production readiness require separate evidence. Production deployment, traffic capacity, assistive-technology coverage, staff MFA and customer identity verification remain separate work. Hosted results for a published candidate belong in its associated Actions run.
