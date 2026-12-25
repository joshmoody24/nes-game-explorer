"""
Asking as one of the run's moves (--goals): what would let somebody out of the rooms beside unknown ground (edges.py), asked of the live archive in memory, in other processes. Rows come back, never a state,
so nothing lent can get into the run; and all an asking begins with is in the rows of those before it and in the archive, so a chunk that was killed and is played again asks the same.
"""
import functools
import math
from typing import Callable, NamedTuple

import edges

SENT_AT_ONCE = 10  # tries: a room's saves go along each time
TRIED = 2  # frames the tries play for each asked in throwaway copies, whatever is asked


class Asker(NamedTuple):
    table: str  # of the facts, where its rows go
    price: Callable  # () -> the frames it needs to begin, or no end if it has nothing to ask
    take: Callable  # (the frames it may play) -> its rows


def take_turns(askers, had, left):
    """
    (table, rows) of those that ask now, off one account: left, in frames. had: {table: the frames it has had}. Who has had the least goes first, and if it can't pay yet, nobody who has had
    more asks: else a cheap one that always has something to ask would spend what a dear one saves up for.
    """
    for asker in sorted(askers, key=lambda asker: had.get(asker.table, 0)):
        price_ = asker.price()
        if price_ == math.inf:
            continue
        if price_ > left:
            return
        rows = asker.take(left)
        left -= sum(map(took, rows))
        yield asker.table, rows


def took(row):
    return row["frames"] + row.get("frames_without", 0)


def price(archive, questions):
    """The frames of the next asking, a round at first, twice as much each time nothing comes of it, less the more rooms it led to that
    were new, but never below the one batch that is played at least. Another way into the same one doesn't count."""
    rooms = len(edges.to_ask(archive, archive.steps.stood_in))
    asked = sum(question.frames + question.frames_without for question in questions)
    batch = edges.BATCH * edges.a_try()
    return max(batch, (rooms * batch + asked) / (1 + len({question.goal for question in questions if question.opened}))) if rooms else math.inf


def take_turn(archive, settings, questions, map_, say):
    """Asks once, for price's frames. Gives its rows: facts.Question's columns but for when."""
    most = price(archive, questions)
    say(f"asking for {most / 1e6:.1f}M frames what would let her out of the rooms beside unknown ground")
    earlier = {question.start: edges.still_true(question, questions, archive.steps.is_the_rooms) for question in questions if question.left}  # the last of each room
    return edges.ask(archive, settings, archive.steps.stood_in, len(questions), most, functools.partial(map_, chunksize=SENT_AT_ONCE), say, earlier)
