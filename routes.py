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

    def buttons(self, route):
        pieces = []
        while route != ROOT:
            pieces.append(self.tail[route])
            route = self.parent[route]
        return b"".join(reversed(pieces))

    def as_data(self):
        return {"route_parent": self.parent, "route_tail": self.tail, "route_length": self.length}

    @classmethod
    def from_data(cls, saved):
        return cls(saved.get("route_parent", []), saved.get("route_tail", []), saved.get("route_length", []))


def from_paths(paths, parents):
    """Routes for an older archive's whole-path list: a path that extends its parent visit's path stores only the
    difference. Returns (routes, the route id of each visit or None)."""
    routes, ids = Routes(), [None] * len(paths)
    for i in sorted((i for i, p in enumerate(paths) if p is not None), key=lambda i: len(paths[i])):
        path, parent = bytes(paths[i]), parents[i] if parents else -1
        if 0 <= parent < len(paths) and ids[parent] is not None and len(paths[parent]) <= len(path) and path.startswith(bytes(paths[parent])):
            ids[i] = routes.add(ids[parent], path[len(paths[parent]):])
        else:
            ids[i] = routes.add(ROOT, path)
    return routes, ids


def visit_buttons(saved, index):
    """The buttons to a saved archive's visit, for either checkpoint format."""
    route = saved["paths"][index]
    if route is None or "route_tail" not in saved:
        return route
    return Routes.from_data(saved).buttons(route)
