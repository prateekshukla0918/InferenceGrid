from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from inferencegrid.errors import ServiceError
from inferencegrid.orchestration.contracts import Edge, Graph, Node
from inferencegrid.orchestration.graph import Ready, ReadyQueue, expand, topology
from inferencegrid.orchestration.lifecycle import ATTEMPT_EDGES, TASK_EDGES, WORKFLOW_EDGES, check
from pydantic import ValidationError


def node(key: str) -> Node:
    return Node(key=key, agent_id=uuid4(), capability="analysis.text", priority=5, input={})


def graph(keys: str, links: str) -> Graph:
    return Graph(
        nodes=[node(k) for k in keys],
        edges=[Edge(parent=pair[0], child=pair[1]) for pair in links.split()],
    )


@pytest.mark.parametrize("links", ["ab bc cd", "ab ac", "ab ac bd cd", "ab cd", ""])
def test_topology(links: str) -> None:
    g = graph("abcd", links)
    t = topology(g)
    assert set(t.order) == set("abcd")
    for edge in g.edges:
        assert t.order.index(edge.parent) < t.order.index(edge.child)
        assert edge.parent in t.parents[edge.child] and edge.child in t.children[edge.parent]


@pytest.mark.parametrize("links", ["ab ba", "ab bc ca", "ab cd dc"])
def test_cycle(links: str) -> None:
    with pytest.raises(ServiceError, match="CYCLIC_GRAPH"):
        topology(graph("abcd", links))


@pytest.mark.parametrize(
    ("keys", "links"), [("aa", ""), ("ab", "aa"), ("ab", "ab ab"), ("ab", "ac")]
)
def test_invalid_edges(keys: str, links: str) -> None:
    with pytest.raises(ValidationError):
        graph(keys, links)


def test_queue_order_and_no_duplicate() -> None:
    now = datetime.now(UTC)
    queue = ReadyQueue()
    for item in [
        Ready(-1, now, UUID(int=1), 1),
        Ready(-2, now, UUID(int=3), 1),
        Ready(-2, now, UUID(int=2), 1),
        Ready(-2, now + timedelta(seconds=1), UUID(int=4), 1),
    ]:
        queue.push(item)
        queue.push(item)
    assert [queue.pop().id.int for _ in range(4)] == [2, 3, 4, 1]
    assert not queue


def test_expansion_is_all_or_nothing() -> None:
    g = graph("ab", "ab")
    edges = graph("abc", "ac cb").edges
    assert topology(expand(g, [node("c")], edges, {"b"}, 0, 1)).order == ("a", "c", "b")
    for name, links, pending, generated, depth, code in [
        ("c", "ac cb", set(), 0, 1, "FROZEN_DEPENDENCY"),
        ("c", "bc cb", {"b"}, 0, 1, "CYCLIC_GRAPH"),
        ("a", "", set(), 0, 1, "DUPLICATE_TASK"),
        ("c", "ac", set(), 16, 1, "TASK_LIMIT"),
        ("c", "ac", set(), 0, 4, "DEPTH_LIMIT"),
    ]:
        with pytest.raises(ServiceError, match=code):
            expand(g, [node(name)], graph("abc", links).edges, pending, generated, depth)
    assert len(g.nodes) == 2 and len(g.edges) == 1


def test_size_and_terminal_guards() -> None:
    full = Graph(nodes=[node(f"n{i}") for i in range(32)], edges=[])
    with pytest.raises(ValidationError):
        Graph(nodes=[*full.nodes, node("more")], edges=[])
    with pytest.raises(ServiceError, match="TASK_LIMIT"):
        expand(full, [node("more")], [], set(), 0, 1)
    for rules, terminal in (
        (WORKFLOW_EDGES, "COMPLETED"),
        (TASK_EDGES, "FAILED"),
        (ATTEMPT_EDGES, "CANCELLED"),
    ):
        with pytest.raises(ServiceError):
            check(rules, terminal, "RUNNING")
