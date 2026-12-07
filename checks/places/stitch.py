"""Places from a stitched map of the world (Josh, Dec 4), offline. Each step's sprite-free background (the visible
name-table tiles) is laid into a shared mosaic: the camera's move is the hint, checked by how well the tiles agree with
what the mosaic already holds there. When they disagree, or the camera jumps, the frame is looked up in every mosaic
piece by voting 4x4-tile patches; a unique match snaps to it (loop closure: deaths, routes restarting, rooms seen
before), no match starts a new piece, and young pieces that come to match an older one are merged into it. Blank
screens are discarded. A place is (piece, the player's mosaic spot // SPOT). Mosaics live in RAM only.
Scored against dead reckoning on the same replayed routes (grading only).
Usage: python checks/places/stitch.py <run> <routes>"""
import os, sys, time
from collections import Counter
import numpy as np
import checkpoints
from controls import FRAMES_PER_STEP, actions
from emulator import Emulator
from explorers import GAME, ROM, SCROLL_RANGE, Settings, moved, world_position
from metroid import map_place
from scoring import report

X, Y = 782, 781  # the picked player bytes
EMPTY = -1
PATCH = 4  # tiles per side of the patches that vote on where a frame sits
MAX_REPEAT = 16  # a patch found more often than this in a piece votes for nothing (repeating walls)
MIN_DETAIL = 32  # tiles unlike the frame's most common one; fewer is a blank screen
MIN_SHARED = 240  # known tiles a check, snap or merge needs (a quarter screen)
MERGE_EVERY, YOUNG = 8, 400  # steps between checks of a young piece (fewer frames than YOUNG) against the others


def visible_tiles(nametable, scroll, side_by_side):
    tiles = np.frombuffer(bytes(nametable), np.uint8)
    t0, t1 = tiles[:960].reshape(30, 32), tiles[1024:1984].reshape(30, 32)
    world = np.hstack([t0, t1]) if side_by_side else np.vstack([t0, t1])
    x, y = scroll
    return world[np.ix_((y // 8 + np.arange(30)) % world.shape[0], (x // 8 + np.arange(32)) % world.shape[1])]


def patch_keys(tiles):
    """A hash of every PATCH x PATCH patch, by its top-left tile; 0 where the patch has an empty spot or one tile kind."""
    t = (tiles.astype(np.int64) + 1).astype(np.uint64)
    h, w = t.shape[0] - PATCH + 1, t.shape[1] - PATCH + 1
    if h < 1 or w < 1:
        return np.zeros((0, 0), np.uint64)
    key, lo, hi = np.zeros((h, w), np.uint64), t[:h, :w].copy(), t[:h, :w].copy()
    for i in range(PATCH):
        for j in range(PATCH):
            part = t[i:i + h, j:j + w]
            key = key * np.uint64(1000003) + part
            lo, hi = np.minimum(lo, part), np.maximum(hi, part)
    key[(lo == 0) | (lo == hi)] = 0
    return key


class Piece:
    def __init__(self, name):
        self.name, self.frames, self.alias = name, 0, None  # alias: (piece merged into, tile offset y, x)
        self.tiles, self.top, self.left, self._keys = np.full((0, 0), EMPTY, np.int16), 0, 0, None

    def window(self, ty, tx, h, w):
        out = np.full((h, w), EMPTY, np.int16)
        y0, x0 = max(ty, self.top), max(tx, self.left)
        y1, x1 = min(ty + h, self.top + self.tiles.shape[0]), min(tx + w, self.left + self.tiles.shape[1])
        if y0 < y1 and x0 < x1:
            out[y0 - ty:y1 - ty, x0 - tx:x1 - tx] = self.tiles[y0 - self.top:y1 - self.top, x0 - self.left:x1 - self.left]
        return out

    def paint(self, ty, tx, tiles, only_empty=False):
        h, w = tiles.shape
        bottom, right = self.top + self.tiles.shape[0], self.left + self.tiles.shape[1]
        if ty < self.top or tx < self.left or ty + h > bottom or tx + w > right:
            top, left = min(self.top, ty - 64), min(self.left, tx - 64)
            grown = np.full((max(bottom, ty + h + 64) - top, max(right, tx + w + 64) - left), EMPTY, np.int16)
            grown[self.top - top:bottom - top, self.left - left:right - left] = self.tiles
            self.tiles, self.top, self.left = grown, top, left
        region = self.tiles[ty - self.top:ty - self.top + h, tx - self.left:tx - self.left + w]
        write = tiles != EMPTY
        if only_empty:
            write &= region == EMPTY
        if write.any():
            region[write] = tiles[write]
            self._keys = None

    def keys(self):
        """Patch keys sorted, with the tile spot each sits at."""
        if self._keys is None:
            k = patch_keys(self.tiles)
            ys, xs = np.nonzero(k)
            order = np.argsort(k[ys, xs])
            self._keys = k[ys, xs][order], ys[order] + self.top, xs[order] + self.left
        return self._keys


def fit(piece, ty, tx, tiles):
    seen = piece.window(ty, tx, *tiles.shape)
    known = (seen != EMPTY) & (tiles != EMPTY)
    return int(known.sum()), int((known & (seen == tiles)).sum())


def locate(tiles, pieces, agree, skip=None, near=None):
    """Where in the mosaic tiles fit, as (piece, tile y, tile x): the nearest good fit within a screen or two of near
    (piece, tile y, tile x), else the one clear best fit anywhere; None when none or several do."""
    k = patch_keys(tiles)
    fy, fx = np.nonzero(k)
    fkeys = k[fy, fx]
    fits = []
    for p in pieces:
        if p is skip or p.alias is not None:
            continue
        keys, ys, xs = p.keys()
        lo, hi = np.searchsorted(keys, fkeys, "left"), np.searchsorted(keys, fkeys, "right")
        n = hi - lo
        use = (n > 0) & (n <= MAX_REPEAT)
        if not use.any():
            continue
        counts = n[use]
        where = np.repeat(lo[use], counts) + np.arange(counts.sum()) - np.repeat(np.cumsum(counts) - counts, counts)
        offsets = np.c_[ys[where] - np.repeat(fy[use], counts), xs[where] - np.repeat(fx[use], counts)]
        votes, tally = np.unique(offsets, axis=0, return_counts=True)
        for oy, ox in votes[np.argsort(-tally)[:8]]:
            known, same = fit(p, oy, ox, tiles)
            if known >= MIN_SHARED and same >= agree * known:
                fits.append((same, p, int(oy), int(ox)))
    fits.sort(key=lambda f: -f[0])
    if near is not None:
        close = [f for f in fits if f[1] is near[0] and max(abs(f[2] - near[1]), abs(f[3] - near[2])) <= 32]
        good = [f for f in close if f[0] >= 0.9 * close[0][0]] if close else []
        if good:
            return min(good, key=lambda f: abs(f[2] - near[1]) + abs(f[3] - near[2]))[1:]
    if not fits or (len(fits) > 1 and fits[1][0] >= 0.9 * fits[0][0]):
        return None
    return fits[0][1:]


def stitch(frames, agree, merging=True):
    """Labels (piece, mosaic y // 32, mosaic x // 32) per step, as assigned at the time and after all merges."""
    pieces, events, began = [], Counter(), time.time()
    raw = np.zeros((len(frames["tiles"]), 3), np.int64)
    piece, at, last = None, None, None  # at: the screen's top-left in piece px; last: (piece, tile y, x) last painted
    for t, (tiles, sc, on, delta, first) in enumerate(zip(frames["tiles"], frames["scroll"], frames["onscreen"], frames["delta"], frames["first"])):
        if first:
            piece = last = None
        if t % 50000 == 0:
            print(f"  step {t}: {dict(events)}, largest piece {max((p.tiles.size for p in pieces), default=0)} tiles, {time.time() - began:.0f} s", flush=True)
        tiles = tiles.astype(np.int16)
        fine = sc % 8
        if (tiles != np.bincount(tiles.ravel()).argmax()).sum() < MIN_DETAIL:
            events["blank"] += 1
            piece = None
            raw[t] = raw[t - 1] if t and not first else (-1, 0, 0)
            continue
        if piece is not None and np.abs(delta).max() > GAME.cut:
            piece = None
            events["jump"] += 1
        if piece is not None:
            at = at + delta
            ty, tx = (at - fine) // 8
            known, same = fit(piece, ty, tx, tiles)
            if known >= MIN_SHARED and same < agree * known:
                events["lost"] += 1
                piece = None
            else:
                events["followed"] += 1
        if piece is None:
            found = locate(tiles, pieces, agree, near=last)
            if found is None:
                piece = Piece(len(pieces)); pieces.append(piece)
                at = sc.copy()
                events["new piece"] += 1
            else:
                piece, ty, tx = found
                at = np.array([ty, tx]) * 8 + fine
                events["snap"] += 1
        ty, tx = (at - fine) // 8
        piece.paint(ty, tx, tiles, only_empty=True)
        piece.frames += 1
        last = (piece, ty, tx)
        if merging and piece.frames < YOUNG and piece.frames % MERGE_EVERY == 0:
            canvas = piece.tiles
            found = locate(canvas, pieces, agree, skip=piece)
            if found is not None:
                target, oy, ox = found
                oy, ox = oy - piece.top, ox - piece.left
                target.paint(piece.top + oy, piece.left + ox, canvas, only_empty=True)
                target.frames += piece.frames
                piece.alias = (target, oy, ox)
                at = at + 8 * np.array([oy, ox])
                piece = target
                last = (piece, *((at - fine) // 8))
                events["merge"] += 1
        raw[t] = (piece.name, *(at + on))

    def root(p):
        shift = np.zeros(2, np.int64)
        while p.alias is not None:
            p, oy, ox = p.alias
            shift += (oy, ox)
        return p.name, *(8 * shift)
    resolved = raw.copy()
    for p in pieces:
        rows = raw[:, 0] == p.name
        name, dy, dx = root(p)
        resolved[rows] = np.c_[np.full(rows.sum(), name), raw[rows, 1] + dy, raw[rows, 2] + dx]
    sizes = Counter(resolved[:, 0].tolist())
    big = sum(1 for p in pieces if p.alias is None and sizes[p.name] >= 50)
    roots = sum(1 for p in pieces if p.alias is None)
    print(f"agree {agree} merging {merging}: {dict(events)}; {roots} pieces ({big} with 50+ steps)", flush=True)
    return raw, resolved


def replay(run, count):
    saves = checkpoints.open_saves(run)
    cfg = saves.config
    settings = Settings(player_bytes=cfg["player_bytes"], player_x_scrolled=cfg["player_x_scrolled"], player_y_screen=cfg["player_y_screen"])
    live = [i for i in saves.live() if saves.paths[i] is not None]
    picked = sorted(np.random.default_rng(0).choice(live, min(count, len(live)), replace=False))
    e = Emulator(os.environ["QUICKNES_CORE"], ROM)
    start = open("cache/power-on.state", "rb").read()
    buttons = actions(True)
    rows = {k: [] for k in ("tiles", "scroll", "delta", "onscreen", "first", "truth", "dead")}
    for i in picked:
        e.load(start)
        cam = prev = e.scroll(start); respawning = 0; side_by_side = True
        for n, b in enumerate(saves.routes.buttons(saves.paths[i])):
            if b == len(buttons) - 1:
                respawning = 60  # START from an idle screen (routes press it only then)
            e.run(buttons[b], FRAMES_PER_STEP)
            s = e.save(); sc = e.scroll(s); m = e.view(s)
            if respawning:
                respawning -= 1; cam = tuple(sc)
            else:
                cam = moved(cam, prev, sc, 16)
            if sc[0] % 256 or sc[1] % 240:
                side_by_side = bool(sc[0] % 256)
            rows["tiles"].append(visible_tiles(e.nametable(s), sc, side_by_side))
            rows["scroll"].append(sc)
            rows["delta"].append([(q - p + r // 2) % r - r // 2 for p, q, r in zip(prev[::-1], sc[::-1], SCROLL_RANGE[::-1])])
            rows["onscreen"].append(((int(m[Y]) - sc[1]) % 240, (int(m[X]) - sc[0]) % 256))
            rows["first"].append(n == 0)
            rows["truth"].append(map_place(m)[:5])
            rows["dead"].append(world_position(cam, sc, m, settings))
            prev = sc
    frames = {k: np.array(v) for k, v in rows.items()}
    frames["scroll"] = frames["scroll"][:, ::-1]  # (y, x), like the mosaic
    print(f"{len(picked)} routes, {len(frames['tiles'])} steps", flush=True)
    return frames


if __name__ == "__main__":
    frames = replay(sys.argv[1], int(sys.argv[2]))
    truth = frames["truth"]
    print(f"{len(np.unique(truth, axis=0))} real spots, {len(np.unique(truth[:, :3], axis=0))} real cells")
    report("dead reckoning, 32 px", frames["dead"] // 32, truth)
    report("dead reckoning, 64 px", frames["dead"] // 64, truth)
    settings = [(float(a), True) for a in os.environ.get("AGREE", "0.85").split(",")] + [(0.85, False)]
    for agree, merging in settings:
        raw, resolved = stitch(frames, agree, merging)
        tag = f"stitched, agree {agree}{'' if merging else ', no merges'}"
        report(tag + ", as assigned, 32 px", np.c_[raw[:, 0], raw[:, 1:] // 32], truth)
        report(tag + ", 32 px", np.c_[resolved[:, 0], resolved[:, 1:] // 32], truth)
        report(tag + ", 64 px", np.c_[resolved[:, 0], resolved[:, 1:] // 64], truth)
