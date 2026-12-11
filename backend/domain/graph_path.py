from collections import defaultdict,deque


def path(edges,source,goal):
    graph=defaultdict(list)
    for e in edges:
        graph[e["entry_node"]].append(e["exit_node"])
    visited={source}
    queue=deque([[source]])
    while queue:
        route=queue.popleft()
        node=route[-1]
        if node==goal:
            return route
        for neighbor in graph[node]:
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append([*route,neighbor])
    return []


def required_path(edges,edition):
    left=path(edges,edition["gate"],edition["checkpoint"])
    right=path(edges,edition["checkpoint"],edition["finish"])
    return [*left,*right[1:]] if left and right else []
