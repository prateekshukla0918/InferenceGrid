# Security and trust boundaries

## Phase 4 worker trust

The supported deployment is a single trusted host. Workers run reviewed code under local operating-system permissions, with private Redis access and loopback HTTP. They require no PostgreSQL login. Processes sharing a checkout and user account may still read its private files. There is no sandbox between tenants or against a malicious local administrator. Never give a workflow author the worker key, socket access or shell control.

- The helper uses a restrictive umask, disables TCP and generates distinct bootstrap keys in ignored development and test directories. For an existing service inject `IG_WORKER_SECRET` privately, at least 32 high-entropy ASCII characters, and use Redis ACLs. Local HTTP bearer values are unencrypted. Keep the listener on loopback. Restrict internal routes at any proxy.
- A bootstrap key admits new workers for the configured pool. The registration response carries a fresh random token. PostgreSQL keeps its SHA-256 digest. Subsequent calls check the token, worker ID, instance and liveness. A stolen bootstrap key can register a new trusted process. Rotate it and retire compromised sessions separately. A changed bootstrap key alone does not revoke active worker tokens.
- Worker identity permits scoped execution, never general context writes. The API validates agent membership, capability, immutable input, output shape and lease before accepting work. Treat workers as trusted to compute honestly. A broker writer can still disrupt availability. Mutually authenticated transport and independent service accounts remain deployment work.
- Workers and the API log identifiers and dispositions without payloads, headers, connection strings or authentication tokens. Only operators can list fleet data. Ordinary users inspect attempts inside their own workflows. SIGTERM is cooperative and cannot reverse external actions.

## Phase 1 controls and limits

The backend is for private local use. The full threat model below includes planned controls for later components. No penetration test or public deployment review has been performed.

- Registration normalizes email and always creates an owner. PostgreSQL enforces uniqueness. Argon2id uses 32 MiB, three passes and one lane. Offload to a thread with two concurrent hashing slots per process. The login path verifies a dummy hash for unknown users.
- An ItsDangerous timed signature protects account ID, revocation epoch, explicit expiry and a random CSRF token. The payload is readable and contains no password or raw signing key. The `ig_session` cookie is HttpOnly, SameSite Strict, scoped to `/api/v1` and Secure for production. Default lifetime is one hour. Verify signature, age, expiry, enabled user and epoch on each authorized request. Logout increments the epoch under a row lock and clears the browser cookie. Key rotation invalidates all existing cookies.
- Cookie-authenticated writes check a trusted Origin and a matching `X-CSRF-Token`. Registration and login require a trusted Origin too. No cross-origin browser access is enabled. Only loopback development can use plain HTTP. Production must set `IG_ENV=production` explicitly with externally managed credentials and HTTPS origins. Do not use the local profile behind a public proxy.
- Fixed one-minute in-process windows limit registration and login together to 30 requests per source and 10 per normalized account. Draft, registry and history operations share a 120-request per-user window. Counters reset on restart and do not coordinate multiple instances. Requests over 256 KiB are rejected before parsing.
- Owner identity comes from the authenticated account. Draft queries, locks, creation retries and history cursors bind to it. A foreign draft is indistinguishable from an absent draft. No submitted code, URL, agent or model is invoked.
- Local provisioning uses peer authentication over private Unix sockets and separate development and test roles. The operating-system owner controls the cluster. Keep generated environment files private. Structured request records omit raw paths, queries, bodies, headers, connection strings and exception text. A correlation UUID links responses to draft events. Future tracing should add separate trace and span fields and retain this request identifier.
- Integration tests cover ownership, stale writes, revocation, expiry, origin and CSRF failures, redaction and database integrity. Still required before public use are shared abuse controls, TLS and proxy validation, managed secrets and rotation, monitoring, account recovery, backup verification and independent security review.

## Phase 2 collaboration controls

- Registry and collaboration endpoints use the same 120-request authenticated user window and owner checks as drafts. Cookie-authenticated discovery is a POST and requires CSRF and trusted Origin. Foreign IDs return 404. Raw envelopes, mutation, delegation and tool access are private host operations.
- A user chooses only a known role, allowed skills, bounded settings and a subset of role grants. The host pins eligible revision UUIDs and a snapshot digest independently of the user graph. Superseded, disabled, unavailable or foreign revisions cannot send or receive new deliveries. Actor identity comes from trusted host code, separately from envelope fields. This assumes trusted local code and database access.
- Only the planner delegates, to a different role with an allowed input type. The bus checks the causal chain, UTC window, per-task steps, budgets and application-level replay digest under a workflow lock. The service rejects repeated inputs, stale patches, wrong keys and cross-workflow evidence. See [limits and access rules](AGENT_PROTOCOL.md).
- `fixture.read` accepts no paths. It opens the fixed fixture directory and two names with no-follow flags, refuses non-regular or multiply linked files, enforces 4 KiB per file and checks UTF-8, NULs and the pinned digest. Only exact declaration patterns produce observations. Text cannot trigger network access, shell commands, imports or additional file reads. This tool is for a trusted installation with untrusted fixture contents. Arbitrary repository intake remains out of scope.
- Message APIs omit payloads. Only the owner can retrieve the full typed context. Logs and events use IDs, codes and timings, excluding claims, source text, secrets and provider exceptions. PostgreSQL still holds private structured findings. Deleting a draft removes its interaction records. Protect backups and the synthetic test database accordingly.
- The demo rejects production configuration. Process isolation, remote worker authentication, distributed revocation and an independent public deployment review remain future work.

## Phase 3 execution controls

- Validate and revalidate at admission. Only current owner-scoped agent IDs with compatible versioned capabilities and tool grants are selectable. Recheck availability at claim preparation and delivery. A user cannot submit executable code, arbitrary result references, runtime mutations or a worker identity.
- Bind each assignment to one live task, attempt and generation. Persist the winning result only under the workflow lock with a valid deadline. Stale, closed or cancelled work loses write authority. Signed sessions, trusted Origin, CSRF, per-user throttles and correlated errors cover start, cancellation, results and event history. Task and attempt lookups check the parent workflow and owner.
- The scheduler permits four active runs, up to four local slots, 32 total nodes, 16 generated nodes, one approved expansion of at most three branches, 64 receipts and 128 KiB of context. Timeouts can only shorten the workflow window. Role and source checks apply again to generated work.
- Run one API process. Do not use multiple Uvicorn workers or reload mode for in-flight jobs. Database guards protect stored results but local signals and semaphores do not coordinate hosts. Inspect interrupted runs using the [lifecycle procedure](WORKFLOW_LIFECYCLE.md). No public deployment review has been performed.

## Assets and boundaries

Protect user identity, workflow inputs and outputs, repository content, worker authority, provider credentials, model usage and host capacity. An authenticated owner can still submit malicious input. A worker is a trusted process with limited grants. An agent's generated decisions, provider output, Redis entries, browser frames and repository contents are untrusted.

1. Browser → gateway crosses the identity and ownership boundary. Internal worker endpoints use a separate listener and credential domain.
2. Gateway → PostgreSQL is the durable policy boundary. Only the control plane may authorize state transitions. Redis messages carry references, never credentials or permission grants.
3. Worker → tools and provider crosses the data and side-effect boundary. The engine decides which inputs can leave a task and where they may go.
4. Snapshot → parser → model → report crosses multiple untrusted-content boundaries. Treat every transformation as capable of carrying hostile instructions or sensitive data.
5. Logs, traces, metrics, events and caches are separate disclosure surfaces. Apply minimization before emission.

## MVP risk register

| Threat | Required mitigation | Negative acceptance check |
| --- | --- | --- |
| Credential theft and session replay | Use a maintained [Argon2id implementation](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html) with unique salts and a locally measured memory limit. Sign short-lived HttpOnly, SameSite cookies, require Secure over HTTPS, verify CSRF and Origin, revoke by session epoch. | Reuse after logout and cross-origin mutations fail. |
| Cross-owner access | Require owner predicates for runs, agents, snapshots, nested IDs, event replay, metrics and cache reads. Restrict fleet views and model provisioning to operators. | Substitute a second user's IDs at every read, write and subscription. No data or existence disclosure. |
| Forged worker or slot inflation | Provision separate per-principal credentials, restrict queue ACLs and internal routes, bind incarnation, pool and capacity server-side. Validate increasing heartbeat sequence and assigned attempt. | User cookie, stale incarnation and forged capacity cannot renew or claim. |
| Duplicate or replayed deliveries | Check generation, attempt, lease, state, worker and payload digest under lock. Deduplicate messages and commit one winning outcome. | Repeat a delivery before and after success and submit an obsolete result. |
| Secret disclosure | Load secrets from ignored environment or a secret store. Keep sample values blank. Reject missing required secrets at startup. Separate database, session, worker and remote provider credentials. | Scan staged files, errors, traces and exports for synthetic canaries. Rotate any exposed credentials. |
| Brute force or resource abuse | Limit login by source and account, registration by source and actions by principal. Cap body size, connected sockets, active workflows, queue headroom, file bytes, model calls, retries and cumulative token reservations. Return 429 on throttling. | Concurrent submissions cannot overspend a budget or exceed provisioned capacity. |
| Invalid input and injection | Strict typed schemas, parameterized SQL, field allowlists, bounded nesting, normalized paths, escaped text rendering and no raw HTML from agents. | Unknown fields, oversized messages, unsafe paths and embedded markup stay inert or are rejected. |
| Prompt injection and fabricated findings | Separate trusted policy from quoted data. Validate proposals outside the model, constrain outputs and require independent evidence checks. [OWASP guidance](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html) informs the layered controls. | Instructions in a README cannot change permissions, select a remote provider or certify a finding. |
| Unauthorized delegation and tool misuse | Intersect owner policy, role, workflow, task and tool grants. Require authorized sender, recipient, causal chain and depth. A child cannot expand inherited authority. No general shell tool. | A generated delegation requesting extra permissions is rejected before dispatch. |
| SSRF and endpoint substitution | Accept only operator-provisioned snapshot IDs and model references. Disable arbitrary URL retrieval and repository cloning by submitted address. | Requests for a URL, local service or caller-selected model host cannot trigger a connection. |
| Sensitive telemetry or socket leaks | Log only allowlisted metadata. Exclude tokens, cookies, prompts, source, credentials, raw failures and personal data. Validate [WebSocket origins and messages](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html), recheck permissions and bound buffers. | Revoked sessions lose live access. Synthetic private input never appears in telemetry. |

## Repository intake

The [flagship workflow](DEMO_WORKFLOW.md) starts with an authorized, immutable, read-only snapshot. Source code, comments, filenames, documentation, manifests, lockfiles, generated files and embedded instructions are untrusted data. The tool gateway resolves an opaque owner-scoped reference against an approved local fixture root. Reject absolute paths, traversal, symlinks, device files, external mounts and any open outside the root. Use traversal-safe file access and defend against a path changing between check and open.

Apply proposed initial ceilings of 500 regular text files, 256 KiB per file and 8 MiB total. Ignore binaries, credentials, private keys, environment files, hidden VCS metadata and unsupported archives. Record exclusions and coverage gaps. Bound parsing time and memory. Read supported manifests as data only. Never run submitted code, installer hooks, build scripts, tests, macros, repository agents or commands embedded in documentation. Do not follow links, load repository plugins or resolve remote imports. Verify evidence paths and line ranges against the same pinned snapshot. Escape report text and remove sensitive excerpts.

### Before enabling remote intake

Use a dedicated restricted fetch service with explicit authorized hosts, HTTPS and allowed ports. Reject embedded credentials, redirects by default and non-public addresses including loopback, private, link-local, multicast and metadata destinations in IPv4 and IPv6. Validate all DNS answers and bind the connection to the validated destination with hostname verification. Recheck every allowed redirect and use independent network egress controls. Bound time, response size, decompression and file count. Avoid forwarding credentials. Disable recursive submodules and automatic large-file downloads. See the [OWASP SSRF prevention guidance](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html).

## Public deployment gates

Before exposing any service beyond a trusted local environment, validate TLS and strict proxy/origin configuration, credential rotation, managed worker identity or mutual TLS, least-privilege database and Redis ACLs, per-tenant quotas, durable rate limits, secure recovery flows, abuse alerts, audit access, deletion and backup restoration. Require a dependency and image review, threat-model refresh, isolation tests and an incident response exercise. Disable remote providers until egress, consent, residency, cost and retention policies have been approved. These gates do not imply public deployment is part of the initial release.

## Future execution tools

Executing third-party code is outside MVP scope. Any future proposal needs explicit per-run authorization and independent sandbox review. Require an ephemeral isolated VM or comparably hardened sandbox per job, a non-root identity, read-only snapshot, disposable scratch space, denied network by default, no host sockets, secrets or user home, and CPU, memory, process, disk, output and wall-time limits. Use fixed tool entry points, terminate the whole process tree on timeout, validate exported artifacts and destroy the environment after each job. Never let a model enable a sandbox, change its policy or approve its own output.
