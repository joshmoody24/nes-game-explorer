"""The run's own dice: SplitMix64 (Steele, Lea, Flood 2014; Vigna's splitmix64.c), whole numbers only, so that core/src/dice.rs throws the same."""
from bisect import bisect_right

EVERY_BIT, GAMMA = (1 << 64) - 1, 0x9E3779B97F4A7C15


def _mixed(z):
    z = (z ^ z >> 30) * 0xBF58476D1CE4E5B9 & EVERY_BIT
    z = (z ^ z >> 27) * 0x94D049BB133111EB & EVERY_BIT
    return z ^ z >> 31


class Dice:
    def __init__(self, *seeds):
        """seeds: whole numbers, such as (the run's seed, the worker's number); other seeds, other throws."""
        self._state = 0
        for seed in seeds:
            self._state = _mixed(self._state + int(seed) + GAMMA & EVERY_BIT)

    def throw(self):
        """64 even bits."""
        self._state = self._state + GAMMA & EVERY_BIT
        return _mixed(self._state)

    def below(self, n):
        """A whole number from 0 to n - 1."""
        return self.throw() * n >> 64

    def one_of(self, things):
        return things[self.below(len(things))]

    def share(self):
        """A float from 0 up to 1. Exact: no rounding differs between languages."""
        return (self.throw() >> 11) * 2.0 ** -53

    def chance(self, share):
        """True this share of the time."""
        return self.share() < share

    def drawn(self, cumulative):
        """A position, each as often as its whole-number weight says: cumulative holds the weights' running sums."""
        return bisect_right(cumulative, self.below(int(cumulative[-1])))

    def shuffled(self, things):
        things = list(things)
        for last in range(len(things) - 1, 0, -1):
            other = self.below(last + 1)
            things[last], things[other] = things[other], things[last]
        return things

    def nudge(self):
        """A bell curve around 0 in whole numbers: the ones among 64 even bits, less 32 (spread 4)."""
        return self.throw().bit_count() - 32
