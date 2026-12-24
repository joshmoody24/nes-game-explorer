"""Where a save stands, for the counting and the plan: a room, the way in, and for the plan how strong it is."""
from typing import NamedTuple


class Stand(NamedTuple):
    """From another side the same room can be a different one: a ledge above a shaft, or its floor."""
    room: tuple
    # The last other room a save of its line was kept in, not always the side it came in by: at least 5 to 12 crossings in 100 skipped a room (FINDINGS, Dec 24).
    came_from: tuple | None  # None: it began here
    strength: int = 0  # at least so strong: one of the plan's levels (plan.Strength); whoever counts or stores leaves it 0
