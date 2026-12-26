"""
What could be weakened? Asked in throwaway copies of a room's saves: set bytes low, press random buttons, and see whether something in memory that never once changed in
the whole run changes and stays. A boss whose health is set to 1 falls to a lucky shot, and his death leaves such a mark: "seen in a dream, never yet for real". That byte
low is then what a run can work towards (lines.levels). Only facts.Lines leave the process, never a state.
"""
import contextlib

import numpy as np

import hoard
import workers
from asking import LOOK, SAVES, STEPS, UNTOUCHED, WINS, Spent, a_try, alone, least_part, marks_left, poked, press
from controls import FRAMES_PER_STEP
from facts import Line
from places import SCREEN
from reckoning import Reckoning, camera_move
from supplies import even_odds

TOGETHER = 32  # bytes set low at once: there one health in a group this big still won about as often as alone
PASSES = 60  # each byte is set low once in each: at three boss rooms (Kraid's twice, Ridley's) the health was named 10 times of 10 so


def weaknesses(known, luck, most, states):
    """
    (the Lines of the room whose saves' states these are, how many bytes were asked, the run's still bits but those that change by themselves here); at most most frames. A dear room isn't done by then; what each
    asking tries is drawn afresh, so its next ones go on where this one stopped.
    """
    emulator, supplies = workers.emulator(), {hoard.byte(entry): most for entry, most in known.most.items() if "&" not in entry}
    began = emulator.frames_run
    strong = [poked(state, supplies) for state in states]
    copies = [copy for pair in zip(states, strong) for copy in pair]
    still, falls, rises = known.still.copy(), *np.zeros((2, len(known.still)), bool)
    for k in range(UNTOUCHED):
        fell, rose = while_she_stays(copies[k % len(copies)], even_odds(luck, STEPS))
        falls, rises = falls | fell, rises | rose
        still &= ~(emulator.memory() ^ known.value)
    memories = np.stack([emulator.memory(copy).copy() for copy in copies])
    candidates = np.flatnonzero(falls & ~rises & (memories > 1).any(0))
    found = {}  # (byte, kind of copy) -> its Lines, none if it didn't win alone

    def tried(state, changes, luck_seed):
        if emulator.frames_run - began + a_try() > most:
            raise Spent
        return marks_left(state, changes, luck_seed, still, known.value)

    def low_alone(byte, of_its_kind):
        """A Line for each mark that every win of byte by itself left for good."""
        always, tries = alone(lambda: tried(of_its_kind[luck.integers(len(of_its_kind))], {byte: 1}, int(luck.integers(1 << 30))), UNTOUCHED)
        return [Line({}, (byte,), what, WINS, tries) for what in always]

    with contextlib.suppress(Spent):
        for _ in range(PASSES if len(candidates) else 0):
            for group in np.array_split(luck.permutation(candidates), max(1, round(len(candidates) / TOGETHER))):
                drawn, luck_seed = luck.integers(len(copies)), int(luck.integers(1 << 30))
                state, kind = copies[drawn], drawn % 2  # as it is, or strong: a boss behind a door that ate every shot falls to the strong alone
                if kind:
                    group = np.setdiff1d(group, list(supplies))  # her own energy and shots set low, she isn't strong: Kraid was never named so
                left = lambda part: tried(state, dict.fromkeys(map(int, part), 1), luck_seed)
                if not len(group) or not (won := left(group)):
                    continue
                for byte in least_part(group.tolist(), lambda part: bool(left(part) & won)):
                    if (byte, kind) not in found:
                        found[byte, kind] = low_alone(byte, copies[kind::2])
    return [line for lines in {byte: lines for (byte, _), lines in found.items() if lines}.values() for line in lines], len(candidates), still


def while_she_stays(state, buttons):
    """
    Which bytes fell and which rose in an untouched try before she left the room: a health only falls there. In a try that leaves, none counts as fallen: as the next room
    loads, its number and its walls fall too, and set low those opened ways to nowhere, "changes that never were". It plays on for a while, so that a scroll begun is seen.
    """
    emulator = workers.emulator()
    emulator.load(state)
    camera = Reckoning(emulator, state, (0, 0), {})
    fell, rose = np.zeros((2, len(emulator.memory())), bool)
    press((0,))
    stays, before = emulator.scroll(emulator.save()) == camera.scroll, emulator.memory().copy()  # not a save in the middle of coming in
    for button in [*buttons, *[0] * LOOK]:
        press((button,))
        camera.step(emulator.save())
        stays = stays and camera.sure and all(abs(moved) < SCREEN / 2 for moved in camera.position)
        memory = emulator.memory()
        if stays:
            fell |= memory < before
            rose |= memory > before
        before = memory.copy()
    flipped = emulator.scroll(emulator.save()) != emulator.scroll(state) and camera_move(emulator.scroll(state), emulator.scroll(emulator.save())) == (0, 0)  # no move to the camera, but a game over's screen can come so
    return fell & (stays and not flipped), rose


def a_room():
    """The frames asking one room costs if few bytes go down there and none wins."""
    return (UNTOUCHED + PASSES) * STEPS * FRAMES_PER_STEP


def a_piece():
    """The frames one room is asked for at a time: enough to see which bytes fall and to set a room's few low in every pass, or its thousand in some."""
    return 4 * a_room()
