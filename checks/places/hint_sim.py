"""Dead reckoning with a screenshot hint, offline, from hint_steps.py's data. Places are dead reckoning (the camera
tracked by its moves, restarting at respawns); once a camera jump settles, the sprite-free look of the screen may snap
the camera to where that look was seen before:
  plain       never
  snap        on any known look (the deleted --loop-close)
  near N      only to a sighting of the look within N screens of where dead reckoning already says we are;
              a look seen far from all its sightings is a new sighting
  one-sighting  near N, and only while the look has been seen in one place (a look seen in two is ambiguous)
  masked      dynamic tile kinds (changed under a still camera, learned from the data) blanked out of the look
Truth (grading only): the camera tracked inside each stretch between jumps and respawns, placed on the game's map by
a vote of the stretch's map bytes, read as the room at the camera's leading edge (so the raw row flips mid-shaft).
A wrong-room snap lands on a sighting whose true screen (area, room of the screen's centre) differs.
Usage: python checks/places/hint_sim.py <steps.npz>"""
import sys
import zlib
from collections import Counter
import numpy as np
from explorers import CUT, room_load
from looks import dynamic_tiles, masked_look
from scoring import report

RESPAWN = 60
SIZE = np.array([256, 240])
data = np.load(sys.argv[1])
steps, route, settle_at, windows, changes = data["steps"], data["route"], data["settle_at"], data["windows"], data["changes"]
scroll, on, start, area, map_yx, room_xy = steps[:, :2], steps[:, 2:4], steps[:, 4].astype(bool), steps[:, 5], steps[:, 6:8], steps[:, 8:10]
n = len(steps)
first = np.r_[True, route[1:] != route[:-1]]
jump = np.array([not f and room_load(tuple(scroll[k - 1]), tuple(scroll[k])) for k, f in enumerate(first)])


def short_moves():
    move = np.zeros((n, 2), np.int64)
    move[1:] = (scroll[1:] - scroll[:-1] + SIZE) % (2 * SIZE) - SIZE
    move = np.where(np.abs(move) <= CUT, move, (move + 8) % 16 - 8)  # as moved(): a jump moves only its remainder mod 16
    move[first] = 0
    return move


def truth():
    """Per step: the true camera (x, y) on the game's map in px, and the area, by stretch votes. The map bytes name the
    room at the camera's leading edge in its last direction of travel (the game loads rooms ahead)."""
    move = short_moves()
    stretch = np.cumsum(first | jump | start)
    starts = np.flatnonzero(np.r_[True, stretch[1:] != stretch[:-1]])
    ends = np.r_[starts[1:], n]
    tracked, edge = np.zeros((n, 2), np.int64), np.zeros((n, 2), np.int64)
    for a, b in zip(starts, ends):
        tracked[a:b] = scroll[a] + np.cumsum(move[a:b], axis=0) - move[a]
        travel = np.sign(np.r_[np.zeros((1, 2), int), move[a + 1:b]])
        last = np.maximum.accumulate(np.where(travel != 0, np.arange(b - a)[:, None], 0), axis=0)
        heading = np.take_along_axis(travel, last, axis=0)
        edge[a:b] = np.where(heading > 0, tracked[a:b] + SIZE - 1, np.where(heading < 0, tracked[a:b] - 1, tracked[a:b])) // SIZE
    offset = np.c_[map_yx[:, 1], map_yx[:, 0]] - edge
    camera, areas = np.zeros((n, 2), np.int64), np.zeros(n, np.int64)
    for a, b in zip(starts, ends):
        voted = [Counter(offset[a:b, axis].tolist()).most_common(1)[0][0] for axis in (0, 1)]
        camera[a:b] = tracked[a:b] + np.array(voted) * SIZE
        areas[a:b] = Counter(area[a:b].tolist()).most_common(1)[0][0]
    off_axis = np.c_[map_yx[:, 1], map_yx[:, 0]] != camera // SIZE + (edge - tracked // SIZE)
    off, parked = off_axis.any(axis=1), (off_axis & (tracked % SIZE == 0)).any(axis=1)
    print(f"truth: {len(starts)} stretches; map bytes off the vote on {off.mean():.1%} of steps, "
          f"{parked.sum() / max(off.sum(), 1):.0%} of those with the camera parked on a room edge (waiting at a door)")
    return camera, areas


camera_true, area_true = truth()
player_true = camera_true + on
truth_rows = np.c_[area_true, player_true[:, 1] // 240, player_true[:, 0] // 256, player_true[:, 0] % 256 // 32, player_true[:, 1] % 240 // 32]
screen_true = np.c_[area_true, (camera_true + SIZE // 2) // SIZE]
dynamic = dynamic_tiles(changes)
full_looks = [zlib.crc32(w.tobytes()) for w in windows]
masked_looks = [masked_look(w, dynamic) for w in windows]
look_at = dict(zip(settle_at.tolist(), range(len(settle_at))))


def places(looks, near, unique=False):
    """Dead-reckoned 32 px spots, snapping at settled jumps to a sighting of the look within `near` screens (`unique`:
    only while the look has a single sighting). Also counts the snaps that land in another true room, and those that
    put the camera half a screen or more from where the true camera says the look was first seen."""
    sightings, out = {}, np.zeros((n, 2), np.int64)
    snaps = wrong_room = far_off = 0
    move = short_moves()
    cam, respawning = None, 0
    for k in range(n):
        if first[k]:
            cam, respawning = scroll[k].astype(np.int64), 0
        if start[k]:
            respawning = RESPAWN
        cam = scroll[k].astype(np.int64) if respawning else cam + move[k]
        j = look_at.get(k)
        if looks is not None and j is not None:
            here = sightings.setdefault(looks[j], [])
            candidates = [(np.abs(o + scroll[k] - cam).max(), o, a) for o, a in here if np.all(np.abs(o + scroll[k] - cam) <= near * SIZE)]
            if candidates and (len(here) == 1 or not unique):
                _, o, a = min(candidates, key=lambda c: c[0])
                cam = o + scroll[k]; snaps += 1
                wrong_room += not np.array_equal(screen_true[a], screen_true[k])
                error = (camera_true[k] - camera_true[a]) - (scroll[k] - scroll[a])
                far_off += area_true[a] != area_true[k] or np.any(np.abs(error) >= SIZE // 2)
            else:
                here.append((cam - scroll[k], k))
        respawning = max(0, respawning - 1)
        out[k] = (cam + on[k]) // 32
    return out, f"snaps {snaps}, wrong room {wrong_room}, off >= half a screen {far_off}"


mask_tiles = np.flatnonzero(dynamic)
seen, left, came = changes
print(f"{n} steps, {route.max() + 1} routes, {len(settle_at)} settled jumps; mask: {len(mask_tiles)} of {np.count_nonzero(seen)} tile kinds "
      f"on screen, {seen[dynamic].sum() / seen.sum():.2%} of still-camera tile sightings")
for t in mask_tiles[np.argsort(-(left + came)[mask_tiles])][:20]:
    print(f"  tile {t:3d} (0x{t:02x}): on screen {seen[t]:9d}, changed {left[t] + came[t]:6d} ({(left[t] + came[t]) / max(seen[t], 1):.1%})")
print(f"settled looks: {len(set(full_looks))} distinct full, {len(set(masked_looks))} masked")
report("plain, against the raw map bytes", places(None, 0)[0], np.c_[area, map_yx, room_xy // 32])
for name, looks, near, unique in (("plain", None, 0, False), ("snap on any look (old)", full_looks, np.inf, False),
                                  ("near 1 screen", full_looks, 1, False), ("near 2 screens", full_looks, 2, False),
                                  ("near 1 screen, one-sighting looks", full_looks, 1, True),
                                  ("masked, snap on any look", masked_looks, np.inf, False),
                                  ("masked, near 1 screen", masked_looks, 1, False)):
    labels, snapped = places(looks, near, unique)
    report(f"{name} ({snapped})", labels, truth_rows)
