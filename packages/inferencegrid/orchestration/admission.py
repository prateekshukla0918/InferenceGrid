"""Compile authored nodes into immutable, role-specific assignments before queueing."""

import asyncio
from dataclasses import dataclass
from uuid import UUID, uuid4, uuid5

from pydantic import ValidationError

from inferencegrid.agents.catalog import PRIMARY, Contract, Needs, Role, Skill, allowed_tools
from inferencegrid.agents.evidence import read_fixture, snapshot
from inferencegrid.agents.registry import Registry
from inferencegrid.errors import ServiceError
from inferencegrid.inference.analysis import DEFAULT_CLAIM
from inferencegrid.inference.catalog import Model
from inferencegrid.protocols.agents import (
    AnalysisInput,
    PlanInput,
    SynthesisInput,
    Task,
    Topic,
    VerificationInput,
)

from .contracts import Draft, Edge, Graph, Node
from .graph import Topology, expand, topology


class Spec(Contract):
    id: UUID
    agent: UUID
    key: str
    role: Role
    task: Task
    priority: int
    timeout: int
    depth: int = 0


@dataclass(frozen=True)
class Compiled:
    graph: Topology
    specs: dict[str, Spec]
    snapshot: str
    members: frozenset[UUID]
    coordinator: UUID


def invalid(key: str) -> ServiceError:
    return ServiceError(
        422, "INVALID_TASK", f"Check capability, inputs, grants and required parents of {key}."
    )


def analysis_needs() -> Needs:
    return Needs(required=(Skill.ANALYZE,), tools=("fixture.read",))


def addition(
    graph: Graph,
    planner: str,
    topics: tuple[Topic, ...],
    actor: UUID,
    pending: set[str],
    generated: int,
    depth: int,
) -> tuple[list[Node], list[Edge]]:
    nodes = [
        Node(
            key=f"review_{topic}",
            agent_id=actor,
            capability=Skill.ANALYZE.value,
            priority=50,
            input={"topic": topic},
        )
        for topic in topics
    ]
    # Only connect new branches to explicitly waiting verification joins of this planner.
    joins = {n.key for n in graph.nodes if n.capability == Skill.VERIFY}
    targets = [e.child for e in graph.edges if e.parent == planner and e.child in joins]
    edges = [Edge(parent=planner, child=n.key) for n in nodes]
    edges.extend(Edge(parent=n.key, child=k) for n in nodes for k in targets)
    expand(graph, nodes, edges, pending, generated, depth)
    return nodes, edges


def analysis(node: Node, source: str) -> AnalysisInput:
    data = dict(node.input)
    data.setdefault("claim", DEFAULT_CLAIM)
    if data.get("snapshot_id", "fixture-v1") == "fixture-v1":
        data["snapshot_id"] = source
    return AnalysisInput.model_validate(data)


async def compile_draft(
    registry: Registry, draft: Draft, models: tuple[Model, ...] = ()
) -> Compiled:
    layout = topology(draft.graph)
    if any(m.provider == "groq" for m in models) and (
        draft.provider_mode != "groq"
        or draft.limits.timeout_seconds > 60
        or draft.limits.concurrency != 1
        or draft.limits.token_budget > 7200
        or draft.failure_policy != "fail_fast"
        or len(draft.graph.nodes) > 6
        or sum(n.capability.startswith(("analysis.", "repository.")) for n in draft.graph.nodes) > 3
        or any(n.input.get("expand") for n in draft.graph.nodes)
    ):
        raise ServiceError(
            422,
            "HOSTED_LIMIT",
            "Use Groq, fail fast, ≤6 fixed tasks, ≤3 analyses, concurrency 1, ≤60 seconds and ≤7200 tokens.",
        )
    if draft.provider_mode != "test" and not any(
        m.enabled and m.provider == draft.provider_mode for m in models
    ):
        raise ServiceError(422, "UNSUPPORTED_PROVIDER", "Register an approved model first.")
    source = snapshot(await asyncio.to_thread(read_fixture))
    nodes = {n.key: n for n in draft.graph.nodes}
    specs: dict[str, Spec] = {}
    planner: UUID | None = None
    members: set[UUID] = set()
    proposed: tuple[Topic, ...] = ()
    joins: set[str] = set()
    planned: tuple[UUID, ...] = ()
    for key in layout.order:
        node = nodes[key]
        task_id = uuid4()
        try:
            definition = await registry.get(node.agent_id, active=True)
            role = definition.role
            skill = Skill(node.capability)
            required: tuple[Skill, ...] = (PRIMARY[role],)
            if skill != PRIMARY[role]:
                if role != Role.ANALYSIS or skill != Skill.INVENTORY:
                    raise invalid(key)
                required = (Skill.ANALYZE, Skill.INVENTORY)
            needs = Needs(required=required, tools=allowed_tools(role))
            if not await registry.select(needs, members=frozenset({definition.id})):
                raise invalid(key)
            members.add(definition.id)
            parents = [specs[k] for k in layout.parents[key]]
            data = dict(node.input)
            if data.pop("snapshot_id", "fixture-v1") not in ("fixture-v1", source):
                raise invalid(key)
            if role == Role.PLANNER:
                if planner or parents:
                    raise invalid(key)
                planner = definition.id
                plan = PlanInput.model_validate({**data, "snapshot_id": source})
                if (
                    not plan.question.strip()
                    or (
                        plan.goal == "analysis"
                        and any(
                            n.capability in (Skill.VERIFY, Skill.REPORT) for n in nodes.values()
                        )
                    )
                    or (
                        plan.goal == "verification"
                        and any(n.capability == Skill.REPORT for n in nodes.values())
                    )
                ):
                    raise invalid(key)
                proposed = plan.expand
                if len(proposed) != len(set(proposed)):
                    raise invalid(key)
                if proposed:
                    chosen = await registry.select(analysis_needs())
                    if not chosen:
                        raise invalid(key)
                    members.add(chosen.agent_id)
                    planned = tuple(uuid5(task_id, "review_" + topic) for topic in proposed)
                    addition(draft.graph, key, proposed, chosen.agent_id, set(nodes), 0, 1)
                    joins = {k for k in layout.children[key] if nodes[k].capability == Skill.VERIFY}
                task = Task(requirements=needs, input=plan)
            elif role == Role.ANALYSIS:
                task = Task(requirements=needs, input=analysis(node, source))
            elif role == Role.VERIFIER:
                ids = tuple(p.id for p in parents if p.role == Role.ANALYSIS)
                if (
                    data
                    or (not ids and key not in joins)
                    or len(ids) + (len(proposed) if key in joins else 0) > 12
                ):
                    raise invalid(key)
                # Reserve identities only. The planner outcome must still validate
                # and add the corresponding nodes and edges in its commit.
                if key in joins:
                    ids += planned
                task = Task(
                    requirements=needs,
                    input=VerificationInput(
                        snapshot_id=source,
                        analysis_id=ids[0],
                        additional=ids[1:],
                    ),
                )
            else:
                reviews = [p for p in parents if p.role == Role.VERIFIER]
                if data or len(reviews) != 1:
                    raise invalid(key)
                review = reviews[0]
                refs = VerificationInput.model_validate(review.task.input)
                task = Task(
                    requirements=needs,
                    input=SynthesisInput(**refs.model_dump(), verification_id=review.id),
                )
            specs[key] = Spec(
                id=task_id,
                agent=definition.id,
                key=key,
                role=role,
                task=task,
                priority=node.priority,
                timeout=min(node.timeout_seconds, definition.config.timeout_seconds),
            )
        except (ValueError, ValidationError, ServiceError) as exc:
            if isinstance(exc, ServiceError) and exc.code in ("DUPLICATE_TASK", "TASK_LIMIT"):
                raise
            raise invalid(key) from None
    if sum(6 if s.role == Role.VERIFIER else 4 for s in specs.values()) + 4 * len(proposed) > 64:
        raise ServiceError(422, "MESSAGE_LIMIT", "The graph would exceed 64 local messages.")
    if sum(s.role == Role.SYNTHESIS for s in specs.values()) > 1:
        raise ServiceError(422, "MULTIPLE_REPORTS", "Choose one final synthesis.")
    if (
        draft.provider_mode != "test"
        and not proposed
        and not any(s.role == Role.ANALYSIS for s in specs.values())
    ):
        raise ServiceError(422, "NO_INFERENCE_TASK", "Inference requires an analysis task.")
    return Compiled(
        layout, specs, source, frozenset(members), planner or next(iter(specs.values())).agent
    )
