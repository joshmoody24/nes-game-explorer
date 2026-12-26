"""
Who plays next: the crowd (choice.py), the goals (goals.py) or wondering (wonder.py), a third of the frames each; so a run takes at worst three times as long as by the best of them alone.
Who has nothing to do gives his turns back. Wondering takes its turn at a chunk's start, as it needs every process.
"""
import itertools
import sys

import facts
import goals
import hoard
import wonder
import workers

PARTS = 3


class Turns:
    def __init__(self, archive, crowd, cap):
        self.archive, self.crowd, self.cap, self.asked, self.goals = archive, crowd, cap, [], None

    def wonder(self, connection, run, settings, args, journal):
        """Asks what is due, and sets the goals from all that is known then: the frames it took."""
        self.asked = facts.wonders(connection, run)
        played, wondered = played_by(connection, run)
        left, frames = played / (PARTS - 1) - wondered, 0
        with workers.pool(args.workers) as pool:
            for room, lines, spent in wonder.take_turn(self.archive, settings, self.asked, played_by_all(connection, run), left, args.seed, pool.map, self.tell):
                frames += spent
                journal.wondered(room, lines, spent, frames)
                self.asked.append(facts.Wonder(journal.frames(frames), room, lines, spent))
        self.goals = goals.Goals(self.archive, [(one.room, line) for one in self.asked for line in one.lines], self.crowd.item_age)
        self.cap.spared = self.goals.spared
        self.tell(f"account: {(wondered + frames) / 1e6:.1f}M wondered beside {played / 1e6:.1f}M played")
        return frames

    def levels(self):
        """explorers.Settings.levels: the first line of a room that a low byte brought counts first."""
        return tuple((one.room, byte, *line.what[1:]) for one in self.asked for line in one.lines if line.what[0] == "bit" for byte in line.low)

    def items(self):
        return items_left(self.asked) | hoard.made_for_good(self.archive.tally)

    def pick(self, rng):
        """Of the tries, which aren't wondering's, the goals get their even part."""
        toward = self.goals.pick(rng) if self.goals and rng.random() < 1 / (PARTS - 1) else None
        return self.crowd.pick(rng) if toward is None else toward

    def kept(self, i, memory):
        if self.goals:
            self.goals.kept(i, memory)

    def say(self):
        for line in itertools.islice(self.goals.text() if self.goals else (), 40):
            self.tell(line)

    def tell(self, text):
        print(f"WONDER {text}", file=sys.stderr, flush=True)


def played_by(connection, run):
    """(the run's own frames of play, of wondering)."""
    wondered = sum(one.frames for one in facts.own_wonders(connection, run))
    return facts.frames_so_far(connection, run) - wondered, wondered


def played_by_all(connection, run):
    """The frames of play that made its archive, those of the runs it goes on from too."""
    return 0 if run is None else played_by(connection, run)[0] + played_by_all(connection, facts.parent_run(connection, run))


def items_left(asked):
    """The bytes that rise by what the lines say: to hold such a bit counts as an item."""
    return {line.what[1] for one in asked for line in one.lines if line.what[0] == "bit" and line.what[3]}
