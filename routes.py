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

    def since(self, route, before):
        """The buttons route presses after the route before, which it goes on from (b"" if it doesn't)."""
        pieces = []
        while route not in (before, ROOT):
            pieces.append(self.tail[route])
            route = self.parent[route]
        return b"".join(reversed(pieces)) if route == before else b""

    def ends(self, ids):
        """Those of ids whose buttons begin no other's, one for each line of play."""
        beside = {}  # finds of one try hang beside each other, though the buttons of one begin another's
        for route in ids:
            beside.setdefault(self.parent[route], {})[self.tail[route]] = route
        begins, walked = set(), {ROOT}
        for node in ids:
            while node not in walked:
                walked.add(node)
                begins.update(other for tail, other in beside.get(self.parent[node], {}).items() if self.tail[node].startswith(tail) and tail != self.tail[node])
                node = self.parent[node]
                if node != ROOT:
                    begins.add(beside.get(self.parent[node], {}).get(self.tail[node]))
        return [route for alike in beside.values() for route in alike.values() if route not in begins]

    def subtree(self, ids):
        """
        Only the routes ids use (and their beginnings), renumbered: (Routes, {old id: new id}). A route's parent is always
        added before it, so keeping the original order keeps parents first. Without this every chunk copied, and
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
