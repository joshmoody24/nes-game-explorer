"""
Asking as one of the run's moves (--goals): what would let somebody out of the rooms beside unknown ground (edges.py), asked of the live archive in memory, in other processes. Rows come back, never a state,
so nothing lent can get into the run; and all an asking begins with is in the rows of those before it and in the archive, so a chunk that was killed and is played again asks the same.
"""
import functools
import math

import edges
import facts

SHARE = 1 / 2  # of the frames a run's own tries have played, put into throwaway copies at most, whatever they are asked (account)
SENT_AT_ONCE = 10  # tries: a room's saves go along each time


def account(connection, run):
    """The frames there are for asking now, dreams' (weak.py) and questions' alike. Below nothing: an answer took more than was foretold, and nobody asks until the tries have paid for it."""
    return SHARE * facts.frames_explored(connection, run) - facts.frames_asked(connection, run)


def price(archive, questions):
    """The frames of the next asking, a round at first, twice as much each time nothing comes of it, less the more rooms it led to that
    were new, but never below the one batch that is played at least. Another way into the same one doesn't count."""
    rooms = len(edges.to_ask(archive, archive.steps.stood_in))
    asked = sum(question.frames + question.frames_without for question in questions)
    batch = edges.BATCH * edges.a_try()
    return max(batch, (rooms * batch + asked) / (1 + len({question.goal for question in questions if question.opened}))) if rooms else math.inf


def take_turn(archive, settings, questions, left, map_, say):
    """Asks once left, of the account, pays for the next asking. Gives its rows: facts.Question's columns but for when."""
    most = price(archive, questions)
    if left < most:
        return []
    say(f"asking for {most / 1e6:.1f}M frames what would let her out of the rooms beside unknown ground, {left / 1e6:.1f}M are left for it")
    earlier = {question.start: edges.still_true(question, questions, archive.steps.is_the_rooms) for question in questions if question.left}  # the last of each room
    return edges.ask(archive, settings, archive.steps.stood_in, len(questions), most, functools.partial(map_, chunksize=SENT_AT_ONCE), say, earlier, left)
