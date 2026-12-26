"""
What a game profile says of a moment (game over, a boss's death) as data, a table of tests of memory bytes, so that the core in Rust (core/src/sign.rs)
asks the same. A sign is called with the memory, like a function.
"""
from typing import NamedTuple


class Byte(NamedTuple):
    """Whether the bits of mask in one byte are value."""
    index: int  # as Emulator.memory() counts
    value: int
    mask: int = 255

    def __call__(self, memory):
        return int(memory[self.index]) & self.mask == self.value


class AnyOf(NamedTuple):
    signs: tuple  # none: never true

    def __call__(self, memory):
        return any(sign(memory) for sign in self.signs)


class AllOf(NamedTuple):
    signs: tuple

    def __call__(self, memory):
        return all(sign(memory) for sign in self.signs)


class Not(NamedTuple):
    sign: object

    def __call__(self, memory):
        return not self.sign(memory)


NEVER = AnyOf(())


def table(sign):
    """A sign as sign.rs reads it."""
    match sign:
        case Byte():
            return {"byte": list(sign)}
        case AnyOf(signs):
            return {"any": [table(one) for one in signs]}
        case AllOf(signs):
            return {"all": [table(one) for one in signs]}
        case Not(other):
            return {"not": table(other)}
    raise TypeError(f"not a sign (signs.py), so the core in Rust can't ask it: {sign!r}")
