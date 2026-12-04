# Product requirements

FlowDesk AI is a multi-tenant support operations platform for ecommerce. Its purpose is to help support teams understand requests, retrieve evidence, communicate with customers, and execute authorized operations with verifiable outcomes. The operating principle is **Understand the request. Find the evidence. Propose the action. Verify the result.**

| Actor | Capabilities | Authority and ownership |
| --- | --- | --- |
| Organization administrator | Manage memberships, roles, knowledge, automation settings, analytics, audit access, and integrations | Can grant organization permissions within policy, with last-admin protection. Approval and execution still require an explicit capability. |
| Support agent | Triage and assign tickets, add internal notes, consult customers and orders, review evidence, edit drafts, send replies, and escalate | Access is organization-scoped. Assignment indicates responsibility and does not convey new privileges. Sensitive approvals require an explicitly granted capability. |
| Customer | Submit a request and receive replies through a secured channel | An organization-specific public intake route grants submission only. A case-bound capability grants minimal access after verification. Internal records and general search are staff-only. |

Organization ownership follows verified membership for staff and a server-resolved configuration for public intake. A typed email or order number is a claim. CP02 supports submit-only intake, staff triage and an isolated synthetic demonstration. Customer-facing case access and private order disclosure require the verified delivery and order ownership gate in [security](security.md#customer-identity-and-disclosure), scheduled no earlier than CP06. Unverified cases go to staff with private details withheld. A full customer account system is deferred.

Typical cases include order status, delayed shipments, missing packages, damage, refunds, returns and exchanges, product questions, policy questions, payment issues, and order changes. A delayed-order response needs current fulfillment evidence and policy citations. Damage can lead to a simulated refund proposal containing an amount and reason. Ambiguous customer identity or conflicting evidence requires clarification or escalation. Return, exchange, payment, and order-change cases may remain agent-managed when no permitted operation exists.

Track model intention, proposal, authorization, dispatch, provider receipt, verified business change, and unresolved outcome separately. For any requested action, staff should be able to inspect the target, evidence, approval, effect, and remaining obligations. A response draft is a deliverable for a drafting request. A delivery request requires delivery evidence appropriate to that channel. See [evaluation](evaluation-protocol.md) for precise outcome criteria.
