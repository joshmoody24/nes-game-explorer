"""
Asking as one of the run's moves (--goals): what would let somebody out of the rooms beside unknown ground (edges.py), asked of the live archive in memory, in other processes. Rows come back, never a state,
so nothing lent can get into the run; and all an asking begins with is in the rows of those before it and in the archive, so a chunk that was killed and is played again asks the same.
"""
import functools
import math

import edges

SENT_AT_ONCE = 10  # tries: a room's saves go along each time


def price(archive, questions):
    """The frames of the next asking, by the cards' own formula (cards.py): a round at first, twice as much each time nothing comes of it, less the more rooms it led to that
    were new. Another way into the same one doesn't count: by such two, asking stayed just cheaper than walking and the way was never walked again (P1, Dec 24)."""
    rooms = len(edges.to_ask(archive, archive.steps.stood_in))
    asked = sum(question.frames + question.frames_without for question in questions)
    return (rooms * edges.BATCH * edges.a_try() + asked) / (1 + len({question.goal for question in questions if question.opened})) if rooms else math.inf


def last_asked(questions):
    """The frames the run had played when it last asked, 0 if never. Rows told by hand leave nothing to go on from."""
    return max((question.at_frames for question in questions if question.left), default=0)


def play(archive, settings, questions, most, map_, say):
    """An asking of about most frames: its rows, facts.Question's columns but for when."""
    earlier = {question.start: question.left for question in questions if question.left}  # the last of each room
    rows = edges.ask(archive, settings, archive.steps.stood_in, None, len(questions), most, functools.partial(map_, chunksize=SENT_AT_ONCE), say, earlier)
    return [{name: value for name, value in row.items() if name != "at_frames"} for row in rows]
