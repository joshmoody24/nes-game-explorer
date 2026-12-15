"""
Replays (temporary flag --push): a save holding more makes the saves it beats obsolete once it can get where they got.
So when a kept save beats saves it holds more than, every try from those saves that kept something is pressed again,
button for button, from the new save (one that beats a save holding just the same takes its tries over for later).
Where a replay lands holding more than the save there, the keep rule replaces that save, and its own tries are pressed
again in turn: the improvement spreads along known routes (Antithesis's red door,
https://antithesis.com/blog/2025/metroid/). A replay is only another plan for a try's buttons: choice and the keep rule
stay as they are.
"""
from collections import deque

from keep import Watcher

SHARE = 0.5  # at most this share of the frames goes to replays, so random exploring never stops


class Replays(Watcher):
    def __init__(self):
        self.tries = {}  # live save -> the buttons of each try from it that kept something
        self.waiting = deque()  # (save to start from, buttons)
        self.frames = 0  # spent on replays
        self.retiring = {}  # the tries of saves just retired: Archive.offer retires what a save beats just before keeping it

    def tried(self, start, buttons):
        self.tries.setdefault(start, []).append(buttons)

    def retired(self, i):
        self.retiring[i] = self.tries.pop(i, [])

    def kept(self, save):
        for beaten in save.beaten:
            if beaten in save.holds_more_than:
                self.waiting.extend((save.index, buttons) for buttons in self.retiring[beaten])
            elif self.retiring[beaten]:
                self.tries.setdefault(save.index, []).extend(self.retiring[beaten])
        self.retiring.clear()

    def next(self, archive, frames):
        """(save, buttons) to replay now, or None: none waiting, or replays have had their share of frames. A save beaten
        since its replays were queued passes them on to the save that took over its tries."""
        while self.waiting and self.frames <= SHARE * frames:
            start, buttons = self.waiting.popleft()
            start = archive.attention.heir(start)
            if archive.states.live(start):
                return start, buttons
        return None
