"""Pure graph operations. No database, clock or agent lookup is required here."""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from heapq import heappop, heappush
from uuid import UUID

from inferencegrid.errors import ServiceError

from .contracts import Edge, Graph, Node


@dataclass(frozen=True)
class Topology:
    parents: dict[str, list[str]]
    children: dict[str, list[str]]
    order: tuple[str, ...]


def topology(graph: Graph) -> Topology:
    parents: dict[str, list[str]] = {n.key: [] for n in graph.nodes}
    children: dict[str, list[str]] = {key: [] for key in parents}
    for edge in graph.edges:
        parents[edge.child].append(edge.parent)
        children[edge.parent].append(edge.child)
    # Work on a copy. Admission must preserve the original counts for the joins.
    remaining = {key: len(incoming) for key, incoming in parents.items()}
    ready = deque(k for k, count in remaining.items() if not count)
    order = []
    while ready:
        key = ready.popleft()
        order.append(key)
        for child in children[key]:
            remaining[child] -= 1
            if remaining[child] == 0:
                ready.append(child)
    if len(order) != len(parents):
        blocked = next(k for k, v in remaining.items() if v)
        raise ServiceError(
            422, "CYCLIC_GRAPH", f"Cycle blocks node {blocked}. Check its prerequisites."
        )
    return Topology(parents, children, tuple(order))


def expand(
    graph: Graph,
    nodes: list[Node],
    edges: list[Edge],
    pending: set[str],
    generated: int,
    depth: int,
) -> Graph:
    if not nodes or len(nodes) + generated > 16 or len(nodes) + len(graph.nodes) > 32:
        raise ServiceError(422, "TASK_LIMIT", "Expansion exceeds the task allowance.")
    if not 1 <= depth <= 3:
        raise ServiceError(422, "DEPTH_LIMIT", "Expansion exceeds delegation depth.")
    new = {n.key for n in nodes}
    if len(new) != len(nodes) or new.intersection(n.key for n in graph.nodes):
        raise ServiceError(409, "DUPLICATE_TASK", "Expansion requires fresh node keys.")
    if any(e.child not in new and (e.child not in pending or e.parent not in new) for e in edges):
        raise ServiceError(
            409, "FROZEN_DEPENDENCY", "Only pending joins can acquire a new prerequisite."
        )
    combined = Graph(nodes=graph.nodes + nodes, edges=graph.edges + edges)
    topology(combined)
    return combined


@dataclass(frozen=True, order=True)
class Ready:
    # heapq is a min-heap. Never compare user inputs to break a tie.
    negative_priority: int
    ready_at: datetime
    id: UUID
    generation: int = field(compare=False)


class ReadyQueue:
    def __init__(self) -> None:
        self.heap: list[Ready] = []
        self.queued: set[UUID] = set()

    def push(self, item: Ready) -> None:
        if item.id not in self.queued:
            heappush(self.heap, item)
            self.queued.add(item.id)

    def pop(self) -> Ready:
        item = heappop(self.heap)
        self.queued.remove(item.id)
        return item

    def __bool__(self) -> bool:
        return bool(self.heap)
