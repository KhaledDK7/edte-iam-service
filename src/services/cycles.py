"""Detection of circular role inheritance."""

from collections.abc import Iterable, Iterator


def find_cycles(edges: Iterable[tuple[str, str]]) -> list[list[str]]:
    """Return the circular groups in a role inheritance graph.

    ``edges`` are (child, parent) pairs. Each result is a sorted list of roles that
    can reach each other (a strongly connected component with a loop). The search
    is iterative (Tarjan), so it never loops forever and never hits the recursion
    limit, however deep or circular the data is.
    """
    graph: dict[str, list[str]] = {}
    self_loops: set[str] = set()
    for child, parent in edges:
        graph.setdefault(child, []).append(parent)
        graph.setdefault(parent, [])
        if child == parent:
            self_loops.add(child)

    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    counter = 0

    for root in sorted(graph):
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        work: list[tuple[str, Iterator[str]]] = [(root, iter(graph[root]))]

        while work:
            node, neighbours = work[-1]
            descended = False
            for nxt in neighbours:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(graph[nxt])))
                    descended = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if descended:
                continue

            work.pop()
            if work:
                parent_node = work[-1][0]
                low[parent_node] = min(low[parent_node], low[node])
            if low[node] == index[node]:
                component: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                if len(component) > 1 or component[0] in self_loops:
                    result.append(sorted(component))

    return sorted(result)
