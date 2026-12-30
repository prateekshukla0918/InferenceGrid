# Autonomous Repository Intelligence

**Planned demonstration.** No agent, model, repository analysis or recovery scenario has run. The goal is a reviewable report about an authorized source snapshot, with every published finding traceable to a location in that snapshot.

## Input and graph

An owner chooses a pre-provisioned read-only snapshot, an analysis goal, an explicit provider mode and limits no higher than the [protocol ceilings](AGENT_PROTOCOL.md). The server resolves the pinned revision and digest, applies [repository intake controls](SECURITY.md) and binds the eight role definitions. Default to `fail_fast`. A fixture run demonstrates coordination and must be labeled as such.

```mermaid
flowchart TD
    P[Planner] --> R[Repository Analysis]
    R --> A[Architecture]
    R --> D[Dependency]
    R --> F[Performance Analysis]
    R --> S[Security Analysis]
    A --> V[Evidence Verification]
    D --> V
    F --> V
    S --> V
    V --> Y[Synthesis]
```

The MVP can submit the complete eight-node template. A bounded expansion variant starts with the planner, which proposes the other seven nodes as one approved patch. Both produce the same graph. The four analyses can proceed concurrently after inventory, subject to worker slots. One local model slot can serialize generation while independent file reads overlap. Verification waits for all four successes. Synthesis reads only the verified bundle and approved coverage metadata.

## Shared schemas

All objects are versioned, size-limited and validated. IDs are scoped to the run. Use repository-relative paths normalized by the file service. The snapshot ID resolves to a pinned revision and content digest without revealing host paths.

| Type | Required fields |
| --- | --- |
| `Request` | `snapshot_id: string, goal: string, provider_mode: test or ollama, limits: object` |
| `Plan` | `snapshot_id: string, paths: string[], roles: string[], edges: Edge[], exclusions: string[]`. Edges use the [API graph contract](API.md). |
| `Inventory` | `snapshot_id: string, files: FileRef[], manifests: string[], modules: string[], exclusions: string[]` |
| `FileRef` | `path: string, digest: string, language: string, lines: integer` |
| `Evidence` | `snapshot_id: string, path: string, file_digest: string, start_line: integer, end_line: integer, excerpt_digest: string, observation: string` |
| `Finding` | `id: string, category: string, claim: string, confidence: low/medium/high, evidence: Evidence[], limitations: string[], recommendation: string` |
| `Analysis` | `category: string, findings: Finding[], coverage: string[], unknowns: string[]`. Empty findings are allowed. |
| `VerifiedBundle` | `snapshot_id: string, verified: Finding[], rejected: [{id, reason}], coverage: string[], unknowns: string[]` |
| `Report` | `snapshot_id: string, revision: string, provider_mode: string, summary: string, sections: object, evidence_index: object, limitations: string[], provenance: object` |

## Role contracts

| Agent | Depends on | Input → output | Capability, scoped tools and responsibility |
| --- | --- | --- | --- |
| Planner Agent | None | `Request → Plan` | `workflow.plan`, capability lookup and template validator. Choose authorized paths and assignments within budget. |
| Repository Analysis Agent | Planner | `{snapshot_id, paths} → Inventory` | `repository.inventory`, bounded tree listing and text metadata reader. Classify modules, manifests and exclusions. |
| Architecture Agent | Repository Analysis | `Inventory → Analysis` | `analysis.architecture`, static import reader and scoped excerpts. Map components and observed dependencies. |
| Dependency Agent | Repository Analysis | `Inventory → Analysis` | `analysis.dependencies`, data-only manifest and lockfile readers. Identify declared and resolved versions, noting uncertainty. Never install dependencies. |
| Performance Analysis Agent | Repository Analysis | `Inventory → Analysis` | `analysis.performance`, bounded static syntax reader. Identify possible expensive patterns as hypotheses. Never infer measured latency. |
| Security Analysis Agent | Repository Analysis | `Inventory → Analysis` | `analysis.security`, read-only policy and configuration checklist. Report evidence of configured controls and coverage gaps without executing probes or exposing secrets. |
| Evidence Verification Agent | All four analyses | `{inventory: Inventory, analyses: Analysis[4]} → VerifiedBundle` | `evidence.verify`, independent digest, line-range and claim checks. Accept, reject or mark unsupported. |
| Synthesis Agent | Evidence Verification | `VerifiedBundle → Report` | `report.compose`, constrained report renderer and reference validator. Preserve uncertainty and cite only accepted IDs. |

Agents read immutable inputs and role-filtered projections of upstream committed outputs. Each writes only its own task namespace through context revision checks. The engine owns snapshot identity, graph, counters and the accepted evidence index. Neither an analysis agent nor the synthesizer can approve its own evidence.

## Evidence and report acceptance

1. For each claim require at least one permitted source span, a nonempty observation and an existing file in the same snapshot. Use one-based inclusive line numbers. Compute digests over pinned bytes and an explicitly defined UTF-8 excerpt with LF-normalized line endings. Reject missing, altered, excluded or out-of-range sources.
2. Re-read evidence independently. Verify that the cited text supports the specific claim. Distinguish observed declarations from runtime behavior. A matching digest alone does not prove the interpretation. Reject unsupported generalizations and record uncertainty for human review.
3. Require the verified and rejected ID sets to be disjoint and exhaustive. Refuse duplicate finding IDs. A successful verifier can reject individual claims. If verification itself fails, do not publish a report. An empty verified set yields a coverage-only report with explicit limitations.
4. The report contains snapshot and revision, mode and adapter provenance, executive summary, component map, dependency inventory, performance hypotheses, security-control observations, prioritized recommendations, evidence index by finding ID, exclusions and unresolved questions. Every factual summary sentence and recommendation must reference verified IDs or explicit inventory metadata. Revalidate links, redact excerpts and reject any new unsupported claim before committing COMPLETED.

## Future demonstrations

| Scenario | Controlled setup and action | Expected evidence and pass condition | Status |
| --- | --- | --- | --- |
| End-to-end success | Pin a small fixture with known spans and an unsupported candidate. Run all eight roles. Repeat separately with a real local model. | Timeline shows four independent analyses and one join. Only supported claims reach the report. Verify all cited spans and the actual adapter label. | Pending |
| Worker terminates mid-task | In an isolated test, stop the worker after an analysis claim and before outcome commit. Start a replacement. | Observe expired lease, LOST attempt, RETRY_WAIT, new generation, one winning result and no double release of the join. Reject a late old result. | Pending |
| Model fails | Configure two compatible local revisions and make the preferred adapter temporarily unavailable after selection. Repeat with insufficient remaining tokens. | First request and charge are visible. At most one fallback succeeds within budget, or a typed denial ends the attempt. Never switch silently to fixtures or cloud. Scripted failures verify policy separately. | Pending |

A two-model local demonstration depends on measured memory headroom. Load models sequentially or record the case as pending when the laptop cannot accommodate it.
