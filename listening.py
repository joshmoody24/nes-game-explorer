"""
Whether the game listens to the buttons: a freeze, the item it was for, a game that waits for START, and the end; and whether a refill
lasts. Each is found by playing on from a copy of the moment, which costs frames.
"""
import functools

import numpy as np

from controls import CONSOLE, FRAMES_PER_STEP, actions, button_mask
import game
import hoard
from news import News, Noting, brings

GAME = game.current()

PROBE_FRAMES = 2 * GAME.frozen_steps * FRAMES_PER_STEP  # what one probe_input costs
HOARDED, ITEM, READ = 1, 2, 4  # the marks of bytes a try asks its News about; READ: some rule read it (news.Noting)
SETTLE_FRAMES = GAME.settle_steps * FRAMES_PER_STEP
NOTHING_SEEN = (0, 0)  # a value of 0 brings nothing: gen13's 1392 = 0 (a byte back at 0 when its freeze ended) was "acquired"


def noted(seen, byte, value):
    """Whether value is new for byte beside seen ({byte: see news.brings}); seen notes it either way."""
    bits, highest = seen.get(byte, NOTHING_SEEN)
    seen[byte] = bits | value, max(highest, value)
    return brings(value, (bits, highest))


class Experience:
    """What one worker's tries have met so far, and later ones needn't press to find out again."""

    def __init__(self):
        self.news = None  # what its steps changed, and every value its memory held
        self.noting = None  # its memory, for rules that need asking again only once a byte they read has changed
        # Rooms where a try ended ignoring input and the game listened again (an elevator, a jingle): beaten isn't checked there
        # again. Checking every quiet try end cost 27-36% of the time from saves near an elevator or a pickup.
        self.waits_end = set()

    def begin(self, emulator, state, hoarded, items):
        """The worker's News and its Noting, at the start of a try from state (News.begin)."""
        if not self.news:
            self.news = News(emulator)
            self.news.plays(emulator, actions(True), FRAMES_PER_STEP)
            self.noting = Noting(self.news, READ)
        self.news.begin(state, [hoarded, items, self.noting.read])
        return self.news, self.noting


def watched_freeze(waiting, frozen_since, frozen_at, step, frozen_now, candidates, memory):
    """
    A quiet step's probe while bytes rose (candidates): (waiting, frozen_since, frozen_at, acquired). Frozen: they wait
    for the freeze to end, from its start (frozen_since). Not frozen: the game listens, so what waited is decided now,
    by how long the freeze lasted. Before, such a probe decided nothing, so a short junk freeze (gen13's 1382 = 7) could
    stay waiting into the next pickup's freeze and pass as long, keying a chain on the junk save. (The listen probe in
    Pickups.step, every GAME.listen_every steps of a freeze, also keeps frozen_at current.)
    """
    acquired = []
    if waiting and not frozen_now:
        acquired = [(b, v) for b, v in waiting if memory[b] == v and step - frozen_since >= GAME.long_freeze]
        waiting = []
    if frozen_now:
        frozen_since = frozen_since if waiting else step
        waiting = waiting + [(int(b), int(memory[b])) for b in candidates]
        frozen_at = step
    return waiting, frozen_since, frozen_at, acquired


def presses_start(idle_steps, waiting, frozen_for):
    """Whether a try presses START: after GAME.idle_steps of the game waiting, but not during a freeze that may be a pickup's
    jingle (waiting: bytes that rose in it) until it has lasted GAME.listen_steps: a jingle freezes 54-56 steps, past GAME.idle_steps
    (30) and GAME.long_freeze (32), and START there cut it short. A game over waits for START however long, so it still comes."""
    return idle_steps >= GAME.idle_steps and (not waiting or frozen_for >= GAME.listen_steps)


def probe_input(emulator, state, steps=GAME.frozen_steps):
    """(how many memory bytes two different steps-step inputs leave apart, whether the picture moved) from state;
    puts the emulator back."""
    ends, scrolls = [], []
    for buttons in (button_mask("RIGHT"), button_mask("LEFT", CONSOLE.ACTION[0])):
        emulator.load(state)
        for _ in range(steps):
            emulator.run(buttons, FRAMES_PER_STEP)
        ends.append(emulator.memory().copy())
        scrolls.append(emulator.scroll(emulator.save()))
    emulator.load(state)
    return int(np.count_nonzero(ends[0] != ends[1])), not (scrolls[0] == scrolls[1] == emulator.scroll(state))


def frozen(emulator, state):
    """Whether the game ignores input at state and holds the picture still (an item's jingle: 2 bytes apart; play:
    44-469; FINDINGS, Dec 5). A door's scroll also ignores input, but moves the picture."""
    apart, moved = probe_input(emulator, state)
    return apart <= GAME.frozen_diff and not moved


def listens_again(emulator, state):
    """The steps the game, left alone from state, takes to listen to input again (None: not within GAME.listen_steps); and
    the frames that took."""
    emulator.load(state)
    for k in range(GAME.listen_every, GAME.listen_steps + 1, GAME.listen_every):
        for _ in range(GAME.listen_every):
            emulator.run(0, FRAMES_PER_STEP)
        if not frozen(emulator, emulator.save()):
            return k, k * FRAMES_PER_STEP + k // GAME.listen_every * PROBE_FRAMES
    return None, GAME.listen_steps * FRAMES_PER_STEP + GAME.listen_steps // GAME.listen_every * PROBE_FRAMES


def beaten(emulator, state):
    """(whether the game is beaten at state, the frames that took): for GAME.beaten_steps steps no button changes
    anything (left and right, nor START or SELECT pressed every GAME.start_every steps; at the end each button alone:
    takes_a_button), and the game goes on by itself all the while (moves_by_itself). Every other wait (a door, an
    elevator, a jingle, a game over's continue) listens sooner; a game that takes START or SELECT (a pause: Zelda's is
    SELECT) is being played, even where the directions do nothing for good; a game that hangs ignores every button too,
    and is over without being beaten."""
    frames = 0
    emulator.load(state)
    for k in range(0, GAME.beaten_steps + 1, GAME.start_every):
        here = emulator.save()
        apart, _ = probe_input(emulator, here)
        frames += PROBE_FRAMES
        if apart > GAME.frozen_diff:
            return False, frames
        if k == GAME.beaten_steps:
            break
        ends = []
        for first in (0, *map(button_mask, CONSOLE.MENU)):
            emulator.load(here)
            emulator.run(first, FRAMES_PER_STEP)
            for _ in range(GAME.start_every - 1):
                emulator.run(0, FRAMES_PER_STEP)
            ends.append(emulator.memory().copy())
        frames += len(ends) * GAME.start_every * FRAMES_PER_STEP
        if any(np.count_nonzero(end != ends[0]) > GAME.frozen_diff for end in ends[1:]):
            return False, frames
    taken, asked = takes_a_button(emulator, here)
    if taken:
        return False, frames + asked
    return moves_by_itself(emulator, state, GAME.beaten_steps), frames + asked + GAME.beaten_steps * FRAMES_PER_STEP


def takes_a_button(emulator, state):
    """(whether any one direction or action button, held GAME.frozen_steps steps and let go as long, leaves the memory elsewhere
    than no button does, the frames that took). probe_input's two inputs do the same on a ledge that lets the player only DOWN."""
    ends = []
    for button in (0, *map(button_mask, ("UP", "DOWN", "LEFT", "RIGHT", *CONSOLE.ACTION))):
        emulator.load(state)
        for held in (button, 0):
            for _ in range(GAME.frozen_steps):
                emulator.run(held, FRAMES_PER_STEP)
        ends.append(emulator.memory().copy())
    return any(np.count_nonzero(end != ends[0]) > GAME.frozen_diff for end in ends[1:]), len(ends) * 2 * GAME.frozen_steps * FRAMES_PER_STEP


def moves_by_itself(emulator, state, steps):
    """Whether the game, left alone from state for steps steps, ends with another picture and more of its memory changed than
    a hung game's clocks change."""
    emulator.load(state)
    memory = emulator.memory().copy()
    emulator.run(0, 1, picture=True)
    picture = emulator.picture()
    emulator.run(0, steps * FRAMES_PER_STEP - 1, picture=True)
    return bool(np.count_nonzero(emulator.memory() != memory) > CONSOLE.HUNG_CHANGES and not np.array_equal(emulator.picture(), picture))


class Pickups:
    """
    A try's acquisitions (an item, a tank): a byte new beside anything its worker has seen (News.rose) while the game ignores
    input (its jingle) for GAME.long_freeze steps or more, holding once the game listens again by itself (waiting: until
    then). Probes cost frames, counted in probe_frames.
    """

    def __init__(self):
        self.acquired, self.waiting, self.frozen_at, self.frozen_since, self.probe_frames = [], [], 0, 0, 0
        self.rose = {}  # of the last GAME.rise_steps steps, those that brought new values -> the bytes

    @property
    def busy(self):
        """Whether it has to see every step."""
        return bool(self.rose or self.waiting)

    def step(self, emulator, state, step, news):
        # A pickup's own steps are loud (83-131 bytes changed, two steps at the missiles'): the freeze shows after.
        if len(news.rose):
            self.rose[step] = news.rose
        if self.rose:
            self.rose = {at: rose for at, rose in self.rose.items() if step - at < GAME.rise_steps}
        memory = news.memory
        if self.rose and news.count <= GAME.quiet_changes:
            candidates = np.unique(np.concatenate(list(self.rose.values())))
            self.probe_frames += PROBE_FRAMES
            self.waiting, self.frozen_since, self.frozen_at, heard = watched_freeze(
                self.waiting, self.frozen_since, self.frozen_at, step, frozen(emulator, state), candidates, memory)
            self.acquired += heard
            self.rose = {}
        elif self.waiting and step - self.frozen_at >= GAME.listen_every:
            self.probe_frames += PROBE_FRAMES
            if frozen(emulator, state):
                self.frozen_at = step  # still watched (see watched_freeze)
            else:
                self.acquired += [(b, v) for b, v in self.waiting if memory[b] == v and step - self.frozen_since >= GAME.long_freeze]
                self.waiting = []

    def end(self, emulator, state, step):
        """The try ended at step: one that ended frozen waits for the game to listen again."""
        if self.waiting:
            idled, frames = listens_again(emulator, state)
            self.probe_frames += frames
            long = idled is not None and step + idled - self.frozen_since >= GAME.long_freeze
            self.acquired += [(b, v) for b, v in self.waiting if long and emulator.memory()[b] == v]


class ItemsInPlay:
    """
    An item byte changes only when something is picked up, and a pickup freezes the game within GAME.rise_steps: an item
    byte that changes with no freeze after (a clock, a list that also records other events) is reported (in_play) and
    leaves the list (hoard.item_bytes).
    """

    def __init__(self):
        self.unexplained, self.in_play, self.probe_frames = {}, set(), 0  # item byte -> step it changed with no freeze seen since

    @property
    def busy(self):
        return bool(self.unexplained)

    def step(self, emulator, state, step, changed):
        """changed: the item bytes that did."""
        self.unexplained |= {b: step for b in changed if b not in self.in_play}
        if self.unexplained:
            self.probe_frames += PROBE_FRAMES
            if frozen(emulator, state):
                self.unexplained = {}
            self.in_play |= {b for b, at in self.unexplained.items() if step - at >= GAME.rise_steps}
            self.unexplained = {b: at for b, at in self.unexplained.items() if b not in self.in_play}


class Refills:
    """
    A proven supply (hoard.PROVEN) that rises counts only if it is still above where it was once the game is left alone for
    GAME.settle_steps steps; until then the try's saves aren't kept. A killing blow wraps Metroid's energy to 990-999 for one
    step before it reads 0, and a save taken on it held its place as the healthiest for good (FINDINGS Dec 21).
    """

    def __init__(self, held, hoard_list):
        self.trusted, self.probe_frames = held, 0
        self.proven = [k for k, _ in hoard.proven_entries(hoard_list)]

    def hold(self, emulator, state, held, settings):
        """Whether a save of state, holding held, may be kept."""
        risen = [k for k in self.proven if held[k] > self.trusted[k]]
        if risen:
            settled = held_once_left_alone(emulator, state, settings)
            emulator.load(state)
            self.probe_frames += SETTLE_FRAMES
            if any(settled[k] <= self.trusted[k] for k in risen):
                return False
        self.trusted = held
        return True


def held_once_left_alone(emulator, state, settings):
    """What the player holds once the game has been left alone from state for GAME.settle_steps steps."""
    emulator.load(state)
    emulator.run(0, SETTLE_FRAMES)
    return GAME.holdings(emulator.memory(), settings)


@functools.lru_cache(maxsize=4)
def _proven_since(checked_by, hoard_list):
    """The positions of hoard_list's proven supplies that a check under checked_by didn't ask about. Once for all: a relearn asks it of every live save."""
    unchecked = set(hoard.read_anew(checked_by, hoard_list))
    return frozenset(k for k, entry in hoard.proven_entries(hoard_list) if entry in unchecked)


def lasting_holdings(emulator, state, settings, checked_by=""):
    """What a save of state holds (GAME.holdings), of a proven supply only what lasts, as Refills asks of what a try finds: whoever hands
    the archive holdings that no try checked under today's hoard list reads them by this. checked_by: the list under which Refills or
    this did check them; what is proven since is asked now."""
    held = GAME.holdings(emulator.memory(state), settings)
    doubtful = _proven_since(checked_by, settings.hoard_list)
    if not doubtful:
        return held
    settled = held_once_left_alone(emulator, state, settings)
    return tuple(min(amount, settled[k]) if k in doubtful else amount for k, amount in enumerate(held))


def beaten_at_end(emulator, state, room, changed, died, experience):
    """(whether a try's last step beat the game, the frames that took): checked on a quiet last step (maybe ignoring
    input for good), but not again in a room where a try ended waiting before (Experience.waits_end). changed: how many bytes that step did (None: the try's first)."""
    if changed is None or changed > GAME.quiet_changes or room in experience.waits_end:
        return False, 0
    won, frames = beaten(emulator, state)
    if not won and frames > PROBE_FRAMES and not died:  # a death's freeze isn't the room's: the escape shaft kills often
        experience.waits_end.add(room)
    return won, frames
