# Dashboard product design

CP02-D implements Inbox, Customers, Orders, permission-gated Team, public intake and a live system-status link. The desktop inbox keeps the queue, conversation and context visible together. Tablet moves context below the conversation with a jump link. On mobile a selected ticket has a dedicated workspace and an explicit link back to the queue. The color system uses navy navigation, neutral surfaces, blue primary actions, and text-labeled status and priority chips. [Implemented CP02-D workspace](checkpoints/CP02-D.md)

CP02-E conceals private content when staff leave the tab or the document is suspended. On return or a same-origin session change, the workspace rechecks the server session and mounts a fresh private view. Drafts are held only in the active workspace and may be cleared by revalidation. A failed refresh keeps a reply or note with an unknown outcome blocked until saved records are available for review.

[CP03-D](checkpoints/CP03-D.md) adds a capability-aware Knowledge entry to the same staff shell. Administrators start in the document library. Support staff with published-policy access start in policy retrieval. The library uses bounded pages and shifts from columns to labeled cards on small screens. Ingestion and indexing show named phases and durable receipts. The retrieval view uses excerpts, cosine similarity, and a focus-managed citation dialog that checks the source on opening. Publication, withdrawal, and profile changes invalidate previously displayed evidence in same-origin tabs for the same organization.

The potential-conflict notice requires two visible, relevant documents from the leading review group. The result remains a staff review prompt. [CP03-E qualification](checkpoints/CP03-E.md)

Staff navigation starts with Overview and Shared inbox, followed by Customers, Orders, Knowledge base, Approvals, AI activity, and Analytics. Integrations and Settings appear for authorized roles. Login and Public intake sit outside the staff shell. Use a discoverable organization switcher. Switching clears tenant-keyed client state and redirects from inaccessible detail routes. Deep links must independently authorize the resource.

| Screen | Core interaction |
| --- | --- |
| Login | Submit credentials, show generic failure, indicate session expiry and allow reauthentication. |
| Overview | Show assigned work, pending approvals and operations needing attention. Link numbers to scoped lists. |
| Shared inbox | Filter by state, assignment and priority, select ticket, read conversation, add internal note, draft and edit external reply, inspect evidence and escalate. |
| Customers and Orders | Search within authorized scope, identify ambiguous matches, inspect shipment and order history. |
| Knowledge base | Upload a version, view ingestion progress and errors, preview evidence, publish or withdraw with authority. |
| Approvals | Filter by urgency and status, inspect effect and evidence, approve or reject an exact current version. |
| AI activity | Show run timeline, evidence references, retries and blocked obligations. Distinguish tool receipt from verified result. |
| Analytics | Filter by time range, label denominators and unknowns, provide tables alongside charts. |
| Integrations | Show connection, granted scope and health to administrators. Allow explicit disconnect with impact shown. |
| Settings | Manage memberships, capability grants, safe organization defaults, provider policy and audit access. |

Desktop inbox has three columns. Left is ticket list and filters. Center is conversation, internal notes and composer, with clear visible separation between sending a message and adding a note. Right is customer, order, AI summary, and source evidence. On narrow screens the list and conversation become navigable views and context opens in a focus-managed drawer. Preserve filters in routes, draft text in authorized scoped state, and focus when closing drawers. Maintain stable widths during loading. Show first-use empty states separately from no-results filters, inline retry cues for transient failures, and explicit permission, stale, and offline states. Keep unsafe actions disabled until server reconciliation or fresh review.

An approval dialog states simulated/real mode, target, currency and exact amount or effect, reason, current state, evidence, and version. Require an explicit action label. On conflict reload the current version and request fresh review. Pending, dispatched, succeeded, failed, and unknown outcomes have text labels and accessible status announcements. Show unknown as requiring verification with an owner and last-check timestamp.

Design to WCAG 2.2 AA targets. Use keyboard-operated navigation and controls, visible focus, useful headings and labels, meaningful status region announcements, touch targets, text contrast and reduced motion. Provisional tokens are primary blue `#007BFF`, deep blue `#1A5FED`, white `#FFFFFF`, light gray `#F5F7FA`, charcoal `#111111`, and muted text `#64748B`. Verify actual color pairings, including text on blue and gray, before adopting them. Keep the visual hierarchy restrained and use color plus text to convey state. [WCAG 2.2](https://www.w3.org/TR/WCAG22/)
