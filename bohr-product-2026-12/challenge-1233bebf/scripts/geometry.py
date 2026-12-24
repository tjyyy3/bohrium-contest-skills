"""Layered boxes and orthogonal routes. Grid coordinates until label placement."""
from collections import defaultdict
from heapq import heappop, heappush
from math import ceil, sqrt
from statistics import mean

STEP = 26
AXES = ((1, 0), (0, 1), (-1, 0), (0, -1))


class NoSpace(ValueError):
    pass


def endpoints(edge):
    a, b = edge["from"], edge["to"]
    return (b, a) if edge["direction"] in ("backward", "reverse_inhibit") else (a, b)


def levels(ids, pairs, edges, breadth):
    # Remove DFS back edges only for ranking. Route every original edge.
    adj = {n: [] for n in ids}
    neighbors = defaultdict(list)
    for (a, b), e in zip(pairs, edges):
        if a != b:
            neighbors[a].append(b)
            neighbors[b].append(a)
            if e["direction"] not in ("none", "both"):
                adj[a].append(b)
    order, active, visited = [], set(), set()

    def visit(a):
        active.add(a)
        for b in adj[a]:
            if b not in active and b not in visited:
                visit(b)
        active.remove(a)
        visited.add(a)
        order.append(a)

    for a in ids:
        if a not in visited:
            visit(a)
    rank = dict.fromkeys(ids, 0)
    done = set()
    for a in reversed(order):
        done.add(a)
        for b in adj[a]:
            if b not in done:
                rank[b] = max(rank[b], rank[a] + 1)
    for (a, b), edge in zip(pairs, edges):
        if edge["direction"] in ("none", "both"):
            if len(neighbors[a]) == 1:
                rank[a] = rank[b]
            elif len(neighbors[b]) == 1:
                rank[b] = rank[a]
    groups = defaultdict(list)
    for a in ids:
        groups[rank[a]].append(a)
    layers = []
    for _, group in sorted(groups.items()):
        width = ceil(len(group) / ceil(len(group) / breadth))
        layers.extend(group[i:i+width] for i in range(0, len(group), width))
    index = {a: i for i, row in enumerate(layers) for a in row}
    pos = {a: j - len(row)/2 for row in layers for j, a in enumerate(row)}
    for sign in (1, -1, 1, -1):
        for row in layers[::sign]:
            def center(a):
                return mean([pos[b] for b in neighbors[a] if (index[a]-index[b])*sign > 0] or [pos[a]])
            row.sort(key=center)
            pos.update({a: j - len(row)/2 for j, a in enumerate(row)})
    return layers


def plus(p, d):
    return p[0]+d[0], p[1]+d[1]


def distance(p, q):
    return abs(p[0]-q[0]) + abs(p[1]-q[1])


def route(start, end, blocked, used, bounds):
    # A previous straight can be crossed only at right angles, away from
    # elbows and terminals. Remember incoming heading to price bends.
    x0, y0, x1, y1 = bounds
    queue = [(distance(start, end), 0, start, (0, 0))]
    prev = {(start, (0, 0)): None}
    cost = {(start, (0, 0)): 0}
    while queue:
        _, score, point, incoming = heappop(queue)
        state = point, incoming
        if score != cost[state]:
            continue
        if point == end:
            path = []
            while state:
                path.append(state[0])
                state = prev[state]
            return path[::-1]
        for d in AXES:
            if point in used and d != incoming:
                continue
            nxt = plus(point, d)
            if not (x0 <= nxt[0] <= x1 and y0 <= nxt[1] <= y1):
                continue
            if nxt in blocked and nxt != end:
                continue
            if nxt in used and used[nxt] != abs(d[1]):
                continue
            new = score + 1 + 4 * (incoming != d) + 35 * (nxt in used)
            if new < cost.get((nxt, d), float("inf")):
                cost[nxt, d] = new
                prev[nxt, d] = state
                heappush(queue, (new + distance(nxt, end), new, nxt, d))
    raise NoSpace("no free route between ports")


def compact(path):
    corners = [path[0]]
    for a, b, c in zip(path, path[1:], path[2:]):
        if a[0] != c[0] and a[1] != c[1]:
            corners.append(b)
    return corners + [path[-1]]


def rectangle(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def overlap(a, b, gap=0):
    return (a[0] <= b[2]+gap and b[0] <= a[2]+gap and
            a[1] <= b[3]+gap and b[1] <= a[3]+gap)


def place_labels(paths, boxes, sizes):
    obstacles = list(boxes.values())
    for path in paths:
        obstacles.extend(rectangle(a, b) for a, b in zip(path, path[1:]))
    labels = [None] * len(paths)
    for i in sorted(range(len(paths)), key=lambda i: -sizes[i][0]):
        w, h = sizes[i]
        if not w:
            continue
        path = paths[i]
        choices = []
        for a, b in zip(path, path[1:]):
            length = distance(a, b)
            horizontal = a[1] == b[1]
            for offset in (0, -.2, .2, -.35, .35):
                x = round((a[0]+b[0])/2 + offset*(b[0]-a[0]))
                y = round((a[1]+b[1])/2 + offset*(b[1]-a[1]))
                for sign in (-1, 1):
                    left = x-w//2 if horizontal else x+(16 if sign > 0 else -16-w)
                    top = y+(16 if sign > 0 else -16-h) if horizontal else y-h//2
                    box = left, top, left+w, top+h
                    if not any(overlap(box, obstacle, 13) for obstacle in obstacles):
                        choices.append((abs(offset)*length - min(length, (w if horizontal else h)*2), box))
        if not choices:
            raise NoSpace(f"edge {i+1}: label clearance")
        labels[i] = min(choices)[1]
        obstacles.append(labels[i])
    return labels


def plan(ids, edges, node_sizes, label_sizes, vertical, extra=0):
    pairs = [endpoints(e) for e in edges]
    degree = defaultdict(int)
    for a, b in pairs:
        degree[a] += 1
        degree[b] += 1
    half_w = ceil((max(w for w, h in node_sizes)+42)/(2*STEP))
    half_h = ceil((max(h for w, h in node_sizes)+32)/(2*STEP))
    breadth = max(2, ceil(sqrt(len(ids)*(half_h/half_w if vertical else half_w/half_h))))
    # A single fan needs one level of leaves in spatial order. Splitting
    # that level makes shafts from the back row weave through the front.
    hubs = [u for u in ids if degree[u] == len(edges)]
    fan = (len(ids) > 2 and len(hubs) == 1 and len(edges) == len(ids)-1
           and all(degree[u] == 1 for u in ids if u != hubs[0])
           and all(e["direction"] not in ("none", "both") for e in edges)
           and (len({a for a,b in pairs}) == 1 or len({b for a,b in pairs}) == 1))
    rows = levels(ids, pairs, edges, len(ids) if fan else breadth)
    rank = {a: i for i, row in enumerate(rows) for a in row}
    order = {a: j-(len(row)-1)/2 for row in rows for j, a in enumerate(row)}
    ports = defaultdict(list)
    flow, side = ((0, 1), (1, 0)) if vertical else ((1, 0), (0, 1))
    for i, (a, b) in enumerate(pairs):
        for end, (u, v) in enumerate(((a, b), (b, a))):
            if abs(rank[u]-rank[v]) > 1 and order[u] == order[v] == 0:
                face = side
            elif rank[u] != rank[v]:
                face = flow if rank[u] < rank[v] else (-flow[0], -flow[1])
            elif u == v:
                face = side if order[u] > 0 else (-side[0], -side[1])
            else:
                face = side if order[u] < order[v] else (-side[0], -side[1])
            depth = abs(rank[v]-rank[u])
            ports[u, face].append((order[v], depth if order[v] > 0 else -depth, i, end))
    sizes = {u: [half_w, half_h] for u in ids}
    offsets = {}
    for (u, face), items in ports.items():
        axis = abs(face[0])
        span = 2 if not fan and len(items) >= 3 else 1
        if extra and len(items) > 1:
            span = max(span, ceil((max(label_sizes[i][axis] for _, _, i, _ in items)+32)/STEP))
        for j, (_, _, i, end) in enumerate(sorted(items)):
            offset = round((j-(len(items)-1)/2)*span)
            if span == 1:
                offset = j-len(items)//2 + int(len(items)%2 == 0 and j >= len(items)//2)
            sizes[u][axis] = max(sizes[u][axis], abs(offset)+1)
            offsets[i, end] = offset
    half_w = max(s[0] for s in sizes.values())
    half_h = max(s[1] for s in sizes.values())
    gap_x = max(5, ceil(max((w for w, h in label_sizes), default=0)/STEP)+3) + extra
    gap_y = max(5, ceil(max((h for w, h in label_sizes), default=0)/STEP)+3) + extra
    if fan:
        if vertical:
            gap_x = max(2, ceil(max(w for w,h in label_sizes)/STEP)-2*half_w+3)+extra
        else:
            gap_y = max(2, ceil(max(h for w,h in label_sizes)/STEP)-2*half_h+3)+extra
    if fan:
        leaves = [sizes[u] for u in ids if u != hubs[0]]
        if vertical:
            half_w = max(sz[0] for sz in leaves)
        else:
            half_h = max(sz[1] for sz in leaves)
    sx, sy = 2*half_w + gap_x, 2*half_h + gap_y
    # Spend spare canvas space on the flow channels before adding margins.
    if len(rows) > 1:
        across = max(map(len, rows))-1
        if vertical:
            sy = max(sy, ceil((across*sx+2*half_w-2*half_h)/(len(rows)-1)))
        else:
            sx = max(sx, ceil((across*sy+2*half_h-2*half_w)/(len(rows)-1)))
    centers, boxes, blocked = {}, {}, set()
    for level, row in enumerate(rows):
        for j, u in enumerate(row):
            offset = j-(len(row)-1)/2
            x, y = (round(offset*sx), level*sy) if vertical else (level*sx, round(offset*sy))
            centers[u] = x, y
            half_w, half_h = sizes[u]
            boxes[u] = tuple(t*STEP for t in (x-half_w, y-half_h, x+half_w, y+half_h))
            blocked.update((xx, yy) for xx in range(x-half_w, x+half_w+1)
                           for yy in range(y-half_h, y+half_h+1))
    anchors, outer = {}, {}
    for (u, face), items in ports.items():
        x, y = centers[u]
        dx, dy = face
        half_w, half_h = sizes[u]
        for _, _, i, end in items:
            offset = offsets[i, end]
            a = x+dx*half_w+abs(dy)*offset, y+dy*half_h+abs(dx)*offset
            anchors[i, end] = a
            outer[i, end] = plus(a, face)
            blocked.add(outer[i, end])
    if len(set(outer.values())) != len(outer):
        raise NoSpace("shared port")
    margin = 6 + extra + max(degree.values(), default=0)
    xs, ys = zip(*blocked)
    bounds = min(xs)-margin, min(ys)-margin, max(xs)+margin, max(ys)+margin
    used, crossings = {}, []
    paths = [None]*len(edges)
    for i in sorted(range(len(edges)), key=lambda i: distance(outer[i, 0], outer[i, 1])):
        if fan:
            a, b = pairs[i]
            start, end = anchors[i, 0], anchors[i, 1]
            # Nested elbows: the outside leaf turns closest to the hub.
            leaf = b if a == hubs[0] else a
            t = .35 + .45*abs(order[leaf])/((len(ids)-2)/2)
            if a == hubs[0]:
                t = 1-t
            axis = int(vertical)
            lane = round(start[axis]+(end[axis]-start[axis])*t)
            corners = [(p[0],lane) if vertical else (lane,p[1]) for p in (start,end)]
            line = [start, end] if corners[0] == corners[1] else [start, *corners, end]
            paths[i] = [(x*STEP, y*STEP) for x, y in line]
            continue
        mid = route(outer[i, 0], outer[i, 1], blocked, used, bounds)
        for a, b, c in zip(mid, mid[1:], mid[2:]):
            if b in used:
                crossings.append(tuple(v*STEP for v in b))
                used[b] = None
            else:
                used[b] = 1 if a[1] == c[1] else 0 if a[0] == c[0] else None
        line = compact([anchors[i, 0], *mid, anchors[i, 1]])
        paths[i] = [(x*STEP, y*STEP) for x, y in line]
    labels = place_labels(paths, boxes, label_sizes)
    return boxes, paths, labels, crossings
