"""
Button routes from a run's start state, stored as a tree: each route is a parent route plus the buttons pressed after
it. Saves found by one try share everything up to that try, so storing each route whole held ~30K bytes per save
(200K+ saves: most of a 24 GB cap) where the tree holds one try's buttons per save. Flat lists, not nested objects,
so pickling a deep tree doesn't recurse.
"""
from dataclasses import dataclass, field

ROOT = -1


@dataclass
class Routes:
    parent: list = field(default_factory=list)
    tail: list = field(default_factory=list)  # bytes pressed after the parent route
    length: list = field(default_factory=list)  # total buttons from the start

    def add(self, parent, tail):
        """A new route: parent's route (ROOT for the start) followed by tail. Returns its id."""
        tail = bytes(tail)
        self.parent.append(parent)
        self.tail.append(tail)
        self.length.append((self.length[parent] if parent != ROOT else 0) + len(tail))
        return len(self.tail) - 1

    def prefix(self, route, length):
        """A route for the first length buttons of route (a new node only where length cuts inside one)."""
        if length == 0:
            return ROOT
        while self.parent[route] != ROOT and self.length[self.parent[route]] >= length:
            route = self.parent[route]
        if self.length[route] == length:
            return route
        start = self.length[self.parent[route]] if self.parent[route] != ROOT else 0
        return self.add(self.parent[route], self.tail[route][:length - start])

    def buttons(self, route):
        pieces = []
        while route != ROOT:
            pieces.append(self.tail[route])
            route = self.parent[route]
        return b"".join(reversed(pieces))

    def graft(self, other):
        """Appends other's routes (another archive's tree); other's route id r becomes r + the returned offset."""
        offset = len(self.tail)
        self.parent += [p + offset if p != ROOT else ROOT for p in other.parent]
        self.tail += other.tail
        self.length += other.length
        return offset

    def subtree(self, ids):
        """
        Only the routes ids use (and their beginnings), renumbered: (Routes, {old id: new id}). A route's parent is always
        added before it, so keeping the original order keeps parents first. Without this every focused chunk copied, and
        every merge grafted, the whole tree: it doubled per cycle (a 264K-save archive took 22 GB).
        """
        needed = set()
        for route in ids:
            while route is not None and route != ROOT and route not in needed:
                needed.add(route)
                route = self.parent[route]
        order = sorted(needed)
        renumbered = {old: new for new, old in enumerate(order)}
        kept = Routes([renumbered[self.parent[o]] if self.parent[o] != ROOT else ROOT for o in order],
                      [self.tail[o] for o in order], [self.length[o] for o in order])
        return kept, renumbered

    def as_data(self):
        return {"route_parent": self.parent, "route_tail": self.tail, "route_length": self.length}

    @classmethod
    def from_data(cls, saved):
        return cls(saved.get("route_parent", []), saved.get("route_tail", []), saved.get("route_length", []))


def _common_prefix(a, b):
    n = min(len(a), len(b))
    if a[:n] == b[:n]:
        return n
    low, high = 0, n  # a[:low] == b[:low], a[:high] != b[:high]
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (middle, high) if a[:middle] == b[:middle] else (low, middle)
    return low


def from_paths(paths, parents=None):
    """Routes for whole-path lists (older archives). In sorted order each path shares the most with the one before it
    (as in a trie), so each stores only what follows that shared beginning. Returns (routes, the route id of each
    visit or None). parents is unused: replaced slots made parent links point at unrelated saves."""
    routes, ids = Routes(), [None] * len(paths)
    previous, previous_id = b"", ROOT
    for i in sorted((i for i, p in enumerate(paths) if p is not None), key=lambda i: bytes(paths[i])):
        path = bytes(paths[i])
        shared = _common_prefix(path, previous) if previous_id != ROOT else 0
        ids[i] = routes.add(routes.prefix(previous_id, shared) if shared else ROOT, path[shared:])
        previous, previous_id = path, ids[i]
    return routes, ids


def visit_buttons(saved, index):
    """The buttons to a saved archive's visit, for either checkpoint format."""
    route = saved["paths"][index]
    if route is None or "route_tail" not in saved:
        return route
    return Routes.from_data(saved).buttons(route)


def compact(saved):
    """saved (a checkpoint's data) with its routes rebuilt by from_paths: shares far more than routes converted
    before from_paths looked past whole-prefix parents."""
    whole = [visit_buttons(saved, i) for i in range(len(saved["paths"]))]
    routes, ids = from_paths(whole, saved.get("parents"))
    return {**saved, "paths": ids, **routes.as_data()}
